"""SPEC-003: Risk Management Agent — position sizing, loss caps, veto power."""

from __future__ import annotations

import json
import logging
import os
import time

from config.overrides import apply_overrides
from config.schema import GlobalConfig
from contracts import LiquiditySnapshot, RiskPortfolioState, StrategySignal
from redis_layer.client import RedisClient
from redis_layer.keys import (
    market_liquidity,
    pipeline_active_market_ids,
    risk_events,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations
from risk.evaluator import evaluate_risk
from risk.exposure import OpenPosition
from risk.trade_log_reader import get_trade_logs_since

from agents.base import BaseAgent
from agents.concerns import (
    CycleLatencyRecorder,
    HeartbeatPublisher,
    LatencyGuard,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from alerting.sender import LogAlertSender
from observability.latency_writer import LatencyWriter
from storage.database import DatabaseManager

logger = logging.getLogger(__name__)

WINDOW_24H_SEC = 86400
WINDOW_15MIN_SEC = 900

# MVP: capital_usd for % math; config or portfolio service later
DEFAULT_CAPITAL_USD = 1.0


class RiskManagerAgent(BaseAgent):
    """Risk agent: read TA signals, liquidity, trade logs; evaluate; write risk:portfolio."""

    AGENT_NAME = "risk"

    def __init__(
        self,
        config: GlobalConfig,
        redis_client: RedisClient,
        capital_usd: float | None = None,
    ) -> None:
        super().__init__(self.AGENT_NAME, config, redis_client)
        self._capital_usd = capital_usd if capital_usd is not None else DEFAULT_CAPITAL_USD
        self._market_ids: list[str] = []
        self._markets_evaluated_this_cycle: int = 0
        self._vetoed_this_cycle: int = 0
        self._approved_this_cycle: int = 0
        self._latency_db = DatabaseManager(config.storage.sqlite_path)
        self._latency_db.initialize()
        self.latency_writer = LatencyWriter(self.redis_ops, self._latency_db)
        sys_cfg = config.system
        self._heartbeat = HeartbeatPublisher(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            status_callback=lambda: self._status,
            interval_sec=sys_cfg.heartbeat_interval_sec,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._safe_state = SafeStateManager(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._redis_health = RedisHealthGuard(
            agent_name=self.name,
            redis_client=self.redis_client,
            base_delay_sec=sys_cfg.redis_reconnect_base_delay_sec,
            max_delay_sec=sys_cfg.redis_reconnect_max_delay_sec,
        )
        self._latency_guard = LatencyGuard(
            agent_name=self.name,
            budget_ms=sys_cfg.critical_path_budget_ms,
        )
        self._cycle_recorder = CycleLatencyRecorder(
            redis_ops=self.redis_ops, agent_name=self.name
        )
        self._sync_loop = SyncCycleLoop(
            agent_name=self.name,
            shutdown_event=self._shutdown_event,
            run_cycle=self.run_cycle,
            interval_sec_callable=self._get_cycle_interval_sec,
            safe_state=self._safe_state,
            redis_health=self._redis_health,
            latency_guard=self._latency_guard,
            cycle_recorder=self._cycle_recorder,
            running_callback=lambda: self._running,
            pause_resume_callbacks=(self._pause, self._resume),
        )

    def _get_cycle_interval_sec(self) -> float:
        return float(self.config.system.cycle_interval_sec)

    def _initialize(self) -> None:
        """Load market list, validate risk config."""
        try:
            self._market_ids = getattr(
                self.config.data_pipeline,
                "market_ids",
                [],
            ) or []
            if not self._market_ids:
                logger.info(
                    "[Risk] No market_ids in config; will use pipeline:active_market_ids when set"
                )
            rc = self.config.risk
            if rc.max_position_pct > rc.max_position_pct_hard_cap:
                raise ValueError("max_position_pct cannot exceed max_position_pct_hard_cap")
            if rc.daily_loss_cap_pct <= 0 or rc.daily_loss_cap_pct > 1:
                raise ValueError("daily_loss_cap_pct must be in (0, 1]")
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _cleanup(self) -> None:
        self._heartbeat.stop()

    def _log_cycle_complete(self) -> None:
        run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
        logger.info(
            "event=risk_cycle_complete markets_evaluated=%d vetoed=%d approved=%d run_trace_id=%s",
            self._markets_evaluated_this_cycle,
            self._vetoed_this_cycle,
            self._approved_this_cycle,
            run_trace_id,
        )

    def _get_active_market_ids_from_redis(self) -> list[str]:
        """When config market_ids is empty, use pipeline's published list."""
        try:
            raw = self.redis_ops.string_get(pipeline_active_market_ids())
            if raw:
                ids = json.loads(raw)
                return ids if isinstance(ids, list) else []
        except (json.JSONDecodeError, TypeError):
            pass
        return []

    def run_cycle(self) -> None:
        """One cycle: check stale, read TA signals, evaluate risk, write risk:portfolio."""
        cycle_id = f"cycle_{int(time.time() * 1000)}"
        now_ts = time.time()

        self._markets_evaluated_this_cycle = 0
        self._vetoed_this_cycle = 0
        self._approved_this_cycle = 0

        # 1. Check data staleness
        try:
            stale_val = self.redis_ops.string_get(system_data_stale())
        except Exception as e:
            logger.error("[Risk] Redis read failed: %s", e)
            self._write_veto("stale", now_ts)
            self._vetoed_this_cycle = 1
            self._log_cycle_complete()
            return
        if stale_val == "1":
            logger.warning("[Risk] Data stale — veto")
            self._write_veto("stale", now_ts)
            self._vetoed_this_cycle = 1
            self._log_cycle_complete()
            return

        # 2. Read trade logs (24h and 15 min)
        since_24h = now_ts - WINDOW_24H_SEC
        since_15min = now_ts - WINDOW_15MIN_SEC
        try:
            trade_logs_24h = get_trade_logs_since(self.redis_ops, since_24h)
            trade_logs_15min = get_trade_logs_since(self.redis_ops, since_15min)
        except Exception as e:
            logger.error("[Risk] Failed to read trade logs: %s", e)
            self._write_veto("stale", now_ts)
            self._vetoed_this_cycle = 1
            self._log_cycle_complete()
            return

        # 3. Evaluate for each market with TA signal
        cycle_market_ids = self._market_ids or self._get_active_market_ids_from_redis()
        if not cycle_market_ids:
            run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
            logger.warning(
                "event=no_markets agent=risk run_trace_id=%s",
                run_trace_id,
            )
            self._write_veto("no_markets", now_ts)
            self._vetoed_this_cycle = 1
            self._log_cycle_complete()
            return
        config = apply_overrides(self.config, self.redis_ops)
        evaluated = False
        with self.latency_writer.track_stage(cycle_id, "risk_agent", "eligibility_check"):
            for market_id in cycle_market_ids:
                signal, snapshot = self._read_signal_and_liquidity(market_id)
                if signal is None or snapshot is None:
                    continue
                evaluated = True

                # Open positions: MVP none (Executor not yet writing open orders)
                open_positions: list[OpenPosition] = []

                # Proposed size from Kelly
                proposed_size_pct = 0.0  # Evaluator will use Kelly from probability

                with self.latency_writer.track_stage(cycle_id, "risk_agent", "risk_eval"):
                    state = evaluate_risk(
                        trade_logs_24h=trade_logs_24h,
                        trade_logs_15min=trade_logs_15min,
                        proposed_size_pct=proposed_size_pct,
                        probability=signal.probability,
                        available_liquidity_usd=snapshot.available_liquidity_usd,
                        capital_usd=self._capital_usd,
                        open_positions=open_positions,
                        now_ts=now_ts,
                        config=config,
                    )
                    if state.reason == "drawdown_circuit_breaker":
                        LogAlertSender().send(
                            "drawdown_safe_mode",
                            "Drawdown circuit breaker triggered; entering safe mode",
                        )
                    self._markets_evaluated_this_cycle += 1
                    if state.status == "veto":
                        self._vetoed_this_cycle += 1
                    else:
                        self._approved_this_cycle += 1
                    self._write_risk_portfolio(state)
                break  # Evaluate first market only; overwrite each if multiple

        if not evaluated:
            # No TA signals — write approved with 0 size (Executor abstains)
            self._approved_this_cycle += 1
            self._write_risk_portfolio(
                RiskPortfolioState(
                    status="approved",
                    max_size_pct=0.0,
                    reason="ok",
                    timestamp=now_ts,
                )
            )
        self._log_cycle_complete()

    def _read_signal_and_liquidity(
        self, market_id: str
    ) -> tuple[StrategySignal | None, LiquiditySnapshot | None]:
        """Read signal:ta:{market_id} and market:{id}:liquidity."""
        try:
            sig_data = self.redis_ops.hash_get(signal_ta(market_id))
            liq_raw = self.redis_ops.string_get(market_liquidity(market_id))
        except Exception as e:
            logger.warning("[Risk] Redis read failed for %s: %s", market_id, e)
            return (None, None)
        if not sig_data or "probability" not in sig_data:
            return (None, None)
        try:
            signal = StrategySignal.from_redis_hash(sig_data)
        except (KeyError, ValueError, TypeError) as e:
            logger.warning("[Risk] Invalid TA signal for %s: %s", market_id, e)
            return (None, None)

        snapshot: LiquiditySnapshot | None = None
        if liq_raw:
            try:
                liq_data = json.loads(liq_raw)
                snapshot = LiquiditySnapshot.from_dict(liq_data)
            except (json.JSONDecodeError, KeyError, TypeError) as e:
                logger.warning("[Risk] Invalid liquidity for %s: %s", market_id, e)
        if snapshot is None:
            snapshot = LiquiditySnapshot(
                mid_price=0.5,
                available_liquidity_usd=0.0,
                depth_bps=0.0,
                imbalance=0.5,
            )
        return (signal, snapshot)

    def _write_veto(self, reason: str, now_ts: float, market_id: str = "") -> None:
        self._write_risk_event(market_id, reason, 0.0, now_ts)
        self._write_risk_portfolio(
            RiskPortfolioState(
                status="veto",
                max_size_pct=0.0,
                reason=reason,
                timestamp=now_ts,
            )
        )

    def _write_risk_event(
        self,
        market_id: str,
        reason: str,
        portfolio_exposure_pct: float,
        now_ts: float,
    ) -> None:
        """Append a veto/risk event to the risk:events sorted set (score=ts)."""
        try:
            member = json.dumps({
                "market_id": market_id,
                "reason": reason,
                "portfolio_exposure_pct": portfolio_exposure_pct,
            })
            self.redis_ops.sorted_set_add(risk_events(), {member: now_ts})
            self.redis_ops.sorted_set_trim(risk_events(), 500)
        except Exception as e:
            logger.warning("[Risk] Failed to write risk event: %s", e)

    def _write_risk_portfolio(self, state: RiskPortfolioState) -> None:
        try:
            self.redis_ops.hash_set(risk_portfolio(), state.to_redis_hash())
        except Exception as e:
            logger.error("[Risk] Failed to write risk:portfolio: %s", e)
            raise
