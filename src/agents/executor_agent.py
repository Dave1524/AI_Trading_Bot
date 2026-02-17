"""SPEC-004: Trader/Executor Agent — signal fusion, consumption rule, CLOB adapter, trade log."""

from __future__ import annotations

import logging
import random
import time

from config.schema import GlobalConfig
from contracts import (
    ExitReasonCode,
    LearnerWeights,
    NarrativeSignal,
    RiskPortfolioState,
    StrategySignal,
    TradeOutcome,
)
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_weights_current,
    risk_portfolio,
    signal_narrative,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.base import BaseAgent
from alerting.sender import LogAlertSender
from executor import (
    fuse_signal,
    passes_consumption_rule,
    slippage_reject,
    build_trade_log,
    write_trade_log_to_redis,
    PaperClobAdapter,
    ClobAdapter,
    PlaceResult,
)

logger = logging.getLogger(__name__)

# Paper mode: simulate outcome by probability; realized cost = expected
PAPER_CAPITAL_USD = 1.0


class ExecutorAgent(BaseAgent):
    """Executor agent: read TA/Risk/Learner; fuse; enforce consumption + slippage; place (paper/mock) and write trade log."""

    AGENT_NAME = "executor"

    def __init__(
        self,
        config: GlobalConfig,
        redis_client: RedisClient,
        clob_adapter: ClobAdapter | None = None,
    ) -> None:
        super().__init__(self.AGENT_NAME, config, redis_client)
        self._clob_adapter = clob_adapter  # None -> use Paper when paper_mode
        self._market_ids: list[str] = []

    def _initialize(self) -> None:
        self._market_ids = getattr(self.config.data_pipeline, "market_ids", []) or []
        if not self._market_ids:
            logger.warning("[Executor] No market_ids in config; no-op until configured")
        if self._clob_adapter is None and not self.config.executor.paper_mode:
            raise ValueError("Executor requires clob_adapter when not in paper_mode")
        if self._clob_adapter is None:
            self._clob_adapter = PaperClobAdapter()

    def _cleanup(self) -> None:
        pass

    def run_cycle(self) -> None:
        now_ts = time.time()

        # 1. Data staleness
        try:
            stale_val = self.redis_ops.string_get(system_data_stale())
        except Exception as e:
            logger.error("[Executor] Redis read failed: %s", e)
            return
        if stale_val == "1":
            logger.warning("[Executor] Data stale — skipping cycle")
            return

        # 2. Risk portfolio
        try:
            risk_data = self.redis_ops.hash_get(risk_portfolio())
        except Exception as e:
            logger.error("[Executor] Failed to read risk:portfolio: %s", e)
            return
        if not risk_data or "status" not in risk_data:
            logger.warning("[Executor] No risk:portfolio — skipping")
            return
        try:
            risk_state = RiskPortfolioState.from_redis_hash(risk_data)
        except (KeyError, ValueError, AssertionError) as e:
            logger.warning("[Executor] Invalid risk:portfolio: %s", e)
            return
        if risk_state.status == "veto":
            logger.info("[Executor] Risk veto (%s) — no orders", risk_state.reason)
            return

        # 3. Learner weights (once per cycle)
        weights = self._get_weights()
        min_conf = self.config.risk.min_confidence_threshold
        min_buffer_bps = self.config.playbook.min_edge_buffer_bps
        max_slip = self.config.liquidity.max_slippage_pct

        for market_id in self._market_ids:
            self._process_market(
                market_id=market_id,
                now_ts=now_ts,
                risk_state=risk_state,
                weights=weights,
                min_conf=min_conf,
                min_buffer_bps=min_buffer_bps,
                max_slip=max_slip,
            )

    def _get_weights(self) -> LearnerWeights:
        try:
            data = self.redis_ops.hash_get(learner_weights_current())
            if data:
                return LearnerWeights.from_redis_hash(data)
        except Exception as e:
            logger.warning("[Executor] Failed to read learner weights: %s", e)
        return LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)

    def _process_market(
        self,
        market_id: str,
        now_ts: float,
        risk_state: RiskPortfolioState,
        weights: LearnerWeights,
        min_conf: float,
        min_buffer_bps: float,
        max_slip: float,
    ) -> None:
        ta_signal = self._read_ta_signal(market_id)
        narrative_signal = self._read_narrative_signal(market_id)

        fused = fuse_signal(ta_signal, narrative_signal, weights, min_conf)
        if fused.direction is None:
            logger.debug("[Executor] %s abstain (confidence %.3f)", market_id, fused.confidence)
            return

        if ta_signal is None:
            return
        if not passes_consumption_rule(ta_signal.ev_after_costs_bps, min_buffer_bps):
            logger.info(
                "[Executor] %s ev_after_costs_bps %.1f <= buffer %.1f — skip",
                market_id,
                ta_signal.ev_after_costs_bps,
                min_buffer_bps,
            )
            return

        estimated_slippage_pct = 0.0  # Paper: no real book; tests inject via mock
        if slippage_reject(estimated_slippage_pct, max_slip):
            logger.warning(
                "[Executor] %s slippage %.2f%% > max %.2f%% — reject",
                market_id,
                estimated_slippage_pct * 100,
                max_slip * 100,
            )
            return

        size = risk_state.max_size_pct * PAPER_CAPITAL_USD
        if size <= 0:
            logger.debug("[Executor] %s max_size_pct 0 — skip", market_id)
            return

        result = self._place_with_retry(market_id, fused.direction, size, ta_signal.order_intent.value)
        if not result.success:
            logger.error("[Executor] %s place failed after retries: %s", market_id, result.error_message)
            self._alert_after_failure(market_id, result.error_message)
            return

        # Write trade log (AC-05, STRAT-005 FR-08)
        outcome = self._paper_outcome(ta_signal.probability)
        pnl_pct = 0.01 if outcome == TradeOutcome.WIN else -0.01 if outcome == TradeOutcome.LOSS else 0.0
        realized_bps = ta_signal.expected_cost_bps  # Paper: use expected
        exit_reason = ExitReasonCode.FILLED_TP if outcome == TradeOutcome.WIN else ExitReasonCode.FILLED_SL
        gas_usd = getattr(self.config.cost_model, "gas_usd_per_trade", 0.01)
        trade_id = f"{market_id}:{int(now_ts * 1000)}"
        log = build_trade_log(
            market_id=market_id,
            direction=fused.direction,
            size=size,
            outcome=outcome,
            pnl_pct=pnl_pct,
            timestamp_placed=now_ts,
            expected_cost_bps=ta_signal.expected_cost_bps,
            realized_cost_bps=realized_bps,
            order_intent=ta_signal.order_intent,
            filled=True,
            timestamp_fill=now_ts,
            setup_id=getattr(ta_signal, "setup_id", "unknown"),
            exit_reason_code=exit_reason,
            gas_usd=gas_usd,
            llm_usd=0.0,
        )
        try:
            write_trade_log_to_redis(self.redis_ops, trade_id, log)
        except Exception as e:
            logger.error("[Executor] Failed to write trade:log %s: %s", trade_id, e)

    def _read_ta_signal(self, market_id: str) -> StrategySignal | None:
        try:
            data = self.redis_ops.hash_get(signal_ta(market_id))
            if not data or "probability" not in data:
                return None
            return StrategySignal.from_redis_hash(data)
        except (KeyError, ValueError, TypeError) as e:
            logger.debug("[Executor] Invalid TA signal %s: %s", market_id, e)
            return None

    def _read_narrative_signal(self, market_id: str) -> NarrativeSignal | None:
        try:
            data = self.redis_ops.hash_get(signal_narrative(market_id))
            if not data or "bias" not in data:
                return None
            return NarrativeSignal.from_redis_hash(data)
        except (KeyError, ValueError, TypeError):
            return None

    def _place_with_retry(
        self,
        market_id: str,
        direction: str,
        size: float,
        order_intent: str,
    ) -> PlaceResult:
        retry_max = self.config.executor.retry_max
        backoff_base = self.config.executor.retry_backoff_base_sec
        last_result: PlaceResult = PlaceResult(success=False, error_message="no attempt")
        for attempt in range(retry_max):
            result = self._clob_adapter.place_order(market_id, direction, size, order_intent)
            if result.success:
                return result
            last_result = result
            if attempt < retry_max - 1:
                time.sleep(backoff_base * (2 ** attempt))
        return last_result

    def _alert_after_failure(self, market_id: str, error_message: str | None) -> None:
        msg = (
            f"place failed for {market_id} after {self.config.executor.retry_max} "
            f"retries: {error_message or 'unknown'}"
        )
        logger.critical("[Executor] ALERT: %s", msg)
        LogAlertSender().send("executor_place_failure", msg)

    def _paper_outcome(self, probability: float) -> TradeOutcome:
        """Simulate win/loss for paper mode using signal probability."""
        return TradeOutcome.WIN if random.random() < probability else TradeOutcome.LOSS
