"""SPEC-004: Trader/Executor Agent — signal fusion, consumption rule, CLOB adapter, trade log."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Optional

# #region agent log
def _dbg(m: str, d: dict, h: str = "") -> None:
    try:
        log_path = os.environ.get("DEBUG_LOG_PATH")
        if not log_path:
            base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            log_path = os.path.join(base, ".cursor", "debug-bf3ced.log")
        p = {"sessionId": "bf3ced", "location": "executor_agent.py", "message": m, "data": d, "timestamp": int(time.time() * 1000)}
        if h:
            p["hypothesisId"] = h
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a") as f:
            f.write(json.dumps(p) + "\n")
    except Exception:
        pass
# #endregion

from adapters.types import UnifiedOrder
from adapters.venue_router import VenueExecutionRouter
from config.schema import GlobalConfig
from contracts import (
    BIAS_NEUTRAL,
    BIAS_NO,
    BIAS_YES,
    ExitReasonCode,
    LearnerWeights,
    NarrativeSignal,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
    TradeOutcome,
)
from redis_layer.client import RedisClient
from redis_layer.keys import (
    executor_decisions,
    executor_last_trade,
    executor_metrics,
    learner_weights_current,
    learner_weights_per_setup,
    market_odds,
    metrics_latency_settlement,
    pipeline_active_market_ids,
    pipeline_lifecycle,
    risk_portfolio,
    signal_narrative,
    signal_ta,
    ta_calibration,
    system_data_stale,
    trade_pending,
)
from redis_layer.operations import RedisOperations

from agents.base import BaseAgent
from agents.hl_executor_agent import HLExecutorAgent
from alerting.sender import LogAlertSender
from observability.latency_writer import LatencyWriter
from storage.database import DatabaseManager
from executor import (
    fuse_signal,
    passes_consumption_rule,
    slippage_reject,
    build_trade_log,
    write_trade_log_to_redis,
    PaperClobAdapter,
    ClobAdapter,
    PlaceResult,
    PaperPosition,
    PaperPositionTracker,
    settle_paper_trade,
)
from executor.poly_execution_adapter import PolymarketExecutionAdapter
from executor.trade_log_writer import write_trade_log_to_sqlite

logger = logging.getLogger(__name__)

# Paper mode: realized cost = expected; capital comes from config.executor.paper_capital_usd


class ExecutorAgent(BaseAgent):
    """Executor agent: read TA/Risk/Learner; fuse; enforce consumption + slippage; place (paper/mock) and write trade log."""

    AGENT_NAME = "executor"

    def _get_cycle_interval_sec(self) -> float:
        """In paper mode, run more frequently to catch lifecycle=trading window (avoids T-30s miss)."""
        if self.config.executor.paper_mode:
            return float(getattr(self.config.executor, "cycle_interval_sec", 60))
        return float(self.config.system.cycle_interval_sec)

    def __init__(
        self,
        config: GlobalConfig,
        redis_client: RedisClient,
        clob_adapter: ClobAdapter | None = None,
        storage_db=None,
        hl_executor: HLExecutorAgent | None = None,
    ) -> None:
        super().__init__(self.AGENT_NAME, config, redis_client)
        self._clob_adapter = clob_adapter  # None -> use Paper when paper_mode
        self._storage_db = storage_db  # Optional SQLite DatabaseManager for dual-write
        self._hl_executor = hl_executor
        self._venue_router: VenueExecutionRouter | None = None
        self._market_ids: list[str] = []
        self._rejection_counts: dict[str, int] = {}
        self._skipped_size_zero: int = 0
        self._skipped_abstain: int = 0
        self._orders_opened_this_cycle: int = 0
        self._settled_this_cycle: int = 0
        self._smoke_test_ran: bool = False
        self._metrics: dict[str, int | float] = {
            "fill_count": 0,
            "reject_count": 0,
            "slippage_sum_bps": 0.0,
            "retry_count": 0,
        }
        self._latency_db = DatabaseManager(config.storage.sqlite_path)
        self._latency_db.initialize()
        self.latency_writer = LatencyWriter(self.redis_ops, self._latency_db)

    def _initialize(self) -> None:
        self._market_ids = getattr(self.config.data_pipeline, "market_ids", []) or []
        if not self._market_ids:
            logger.info(
                "[Executor] No market_ids in config; will use pipeline:active_market_ids when set"
            )
        # Restore metrics counters from Redis (survive soft restarts)
        try:
            existing = self.redis_ops.hash_get(executor_metrics())
            if existing:
                self._metrics["fill_count"] = int(existing.get("fill_count", "0"))
                self._metrics["reject_count"] = int(existing.get("reject_count", "0"))
                self._metrics["slippage_sum_bps"] = float(existing.get("slippage_sum_bps", "0.0"))
                self._metrics["retry_count"] = int(existing.get("retry_count", "0"))
        except Exception as e:
            logger.debug("[Executor] Could not restore metrics from Redis: %s", e)
        if self._clob_adapter is None and not self.config.executor.paper_mode:
            raise ValueError("Executor requires clob_adapter when not in paper_mode")
        if self._clob_adapter is None:
            self._clob_adapter = PaperClobAdapter()
        if self.config.executor.paper_mode:
            self._position_tracker = PaperPositionTracker(self.redis_ops)
            # PR E: Cleanup stale paper positions and last-trade keys on startup
            max_age = getattr(
                self.config.executor, "stale_position_max_age_sec", 600
            )
            n = self._position_tracker.clear_stale_positions(time.time(), max_age)
            if n > 0:
                logger.info("[Executor] Startup cleanup removed %d stale keys", n)
        else:
            self._position_tracker = None
        self._paper_capital_usd: float = self.config.executor.paper_capital_usd
        if self._storage_db is not None:
            logger.info("[Executor] SQLite persistence enabled — trades will appear in command center")
        else:
            logger.warning(
                "[Executor] SQLite persistence disabled — trades written to Redis only, not to command center"
            )

        if os.environ.get("SMOKE_TEST") == "1" and not self._smoke_test_ran:
            self._run_smoke_test()
            self._smoke_test_ran = True

        self._venue_router = VenueExecutionRouter(list(self.config.trading.venues))
        if "polymarket" in self.config.trading.venues:
            self._venue_router.register(
                "polymarket", PolymarketExecutionAdapter(self._clob_adapter)
            )

    def _cleanup(self) -> None:
        pass

    def _run_smoke_test(self) -> None:
        """Write one synthetic trade log entry through the real write path.

        Called once from _initialize() when SMOKE_TEST=1.
        Does NOT place an order, open a position, or alter any metrics.
        Sets is_smoke_test=true extra field in the Redis hash.
        """
        market_id = "smoke_test_market"
        trade_id = f"{market_id}:{int(time.time() * 1000)}"
        now_ts = time.time()
        direction = "YES"
        size = 1.0  # $1 nominal
        outcome = TradeOutcome.WIN
        pnl_pct = 0.01  # 1% synthetic win
        setup_id = "smoke_test"
        exit_code = ExitReasonCode.FILLED_TP
        order_intent = OrderIntent.MAKER_LIMIT
        expected_cost_bps = 10.0
        realized_cost_bps = 10.0
        gas_usd = 0.0
        llm_usd = 0.0
        market_slug = "smoke-test"

        logger.info("event=smoke_test_start trade_id=%s", trade_id)
        log = build_trade_log(
            market_id=market_id,
            direction=direction,
            size=size,
            outcome=outcome,
            pnl_pct=pnl_pct,
            timestamp_placed=now_ts,
            expected_cost_bps=expected_cost_bps,
            realized_cost_bps=realized_cost_bps,
            order_intent=order_intent,
            filled=True,
            timestamp_fill=now_ts,
            setup_id=setup_id,
            exit_reason_code=exit_code,
            gas_usd=gas_usd,
            llm_usd=llm_usd,
            market_slug=market_slug,
        )
        try:
            write_trade_log_to_redis(self.redis_ops, trade_id, log)
            extra = log.to_redis_hash()
            extra["is_smoke_test"] = "true"
            # Use the same key pattern as write_trade_log_to_redis but add the extra field.
            self.redis_ops.hash_set(f"trade:log:{trade_id}", extra)
            logger.info("event=smoke_test_redis_ok trade_id=%s", trade_id)
        except Exception as e:
            logger.warning("event=smoke_test_redis_error trade_id=%s error=%s", trade_id, e)
            return

        if self._storage_db is not None:
            try:
                write_trade_log_to_sqlite(
                    self._storage_db,
                    trade_id,
                    log,
                    simulated=True,
                    hypothesis_ids=None,
                    narrative_bias=None,
                    learner_weights_snapshot=None,
                )
                logger.info("event=smoke_test_sqlite_ok trade_id=%s", trade_id)
            except Exception as e:
                logger.warning("event=smoke_test_sqlite_error trade_id=%s error=%s", trade_id, e)
        logger.info("event=smoke_test_complete trade_id=%s", trade_id)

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

    def _check_lifecycle(self) -> bool:
        """Check market lifecycle guard.

        - Live mode: only trade when state is 'trading'.
        - Paper mode: allow trading during 'transitioning' for continuous paper flow,
          but still skip when 'waiting' or any other non-trading state.
        """
        try:
            raw = self.redis_ops.string_get(pipeline_lifecycle())
            if raw:
                data = json.loads(raw)
                state = data.get("state", "trading")
                if state == "trading":
                    return True
                # In paper mode we treat 'transitioning' as trading-allowed to avoid long gaps.
                if self.config.executor.paper_mode and state == "transitioning":
                    logger.info("[Executor] Lifecycle state '%s' in paper_mode — allowing trades", state)
                    return True
                logger.info("[Executor] Lifecycle state '%s' — skipping", state)
                # Record a cycle-level skip decision so dashboard/CLI can explain no trades.
                self._record_decision_event(
                    decision="skip_cycle",
                    reason="lifecycle",
                    extra={"state": state},
                )
                return False
        except Exception:
            pass  # No lifecycle data = assume trading allowed
        return True

    def run_cycle(self) -> None:
        now_ts = time.time()
        venues = self.config.trading.venues
        poly = "polymarket" in venues
        hl_venue = "hyperliquid" in venues

        lc_ok = True
        if poly:
            lc_ok = self._check_lifecycle()
            _dbg("run_cycle lifecycle", {"ok": lc_ok}, "H1")
            if not lc_ok and not hl_venue:
                return
            if not lc_ok and hl_venue:
                logger.info(
                    "[Executor] Polymarket lifecycle blocked — skipping Poly leg; HL may still run"
                )

        # 1. Data staleness (shared bus — applies before any venue leg)
        try:
            stale_val = self.redis_ops.string_get(system_data_stale())
        except Exception as e:
            logger.error("[Executor] Redis read failed: %s", e)
            self._record_decision_event(
                decision="skip_cycle",
                reason="redis_error",
                extra={"stage": "system_data_stale", "error": str(e)},
            )
            return
        _dbg("run_cycle staleness", {"stale_val": stale_val}, "H2")
        if stale_val == "1":
            logger.warning("[Executor] Data stale — skipping cycle")
            self._record_decision_event(
                decision="skip_cycle",
                reason="data_stale",
            )
            return

        if poly and lc_ok:
            # 2. Settle open paper positions before processing new signals
            if self.config.executor.paper_mode:
                self._settle_open_positions(now_ts)

            # 3. Risk portfolio
            try:
                risk_data = self.redis_ops.hash_get(risk_portfolio())
            except Exception as e:
                logger.error("[Executor] Failed to read risk:portfolio: %s", e)
                self._record_decision_event(
                    decision="skip_cycle",
                    reason="risk_read_error",
                    extra={"error": str(e)},
                )
                return
            if not risk_data or "status" not in risk_data:
                logger.warning("[Executor] No risk:portfolio — skipping")
                self._record_decision_event(
                    decision="skip_cycle",
                    reason="risk_missing",
                )
                return
            try:
                risk_state = RiskPortfolioState.from_redis_hash(risk_data)
            except (KeyError, ValueError, AssertionError) as e:
                logger.warning("[Executor] Invalid risk:portfolio: %s", e)
                self._record_decision_event(
                    decision="skip_cycle",
                    reason="risk_invalid",
                    extra={"error": str(e)},
                )
                return
            _dbg("run_cycle risk", {"status": risk_state.status, "max_size_pct": risk_state.max_size_pct}, "H2")
            if risk_state.status == "veto":
                logger.info("[Executor] Risk veto (%s) — no Polymarket orders", risk_state.reason)
                self._record_decision_event(
                    decision="skip_cycle",
                    reason="risk_veto",
                    extra={"risk_reason": risk_state.reason},
                )
                if not hl_venue:
                    return
            else:
                # 4. Learner weights (once per cycle)
                weights = self._get_weights()
                min_conf = self.config.risk.min_confidence_threshold
                min_buffer_bps = self.config.playbook.min_edge_buffer_bps
                max_slip = self.config.liquidity.max_slippage_pct

                self._skipped_size_zero = 0
                self._skipped_abstain = 0
                self._orders_opened_this_cycle = 0
                self._settled_this_cycle = 0
                cycle_market_ids = self._market_ids or self._get_active_market_ids_from_redis()
                _dbg("run_cycle markets", {"count": len(cycle_market_ids), "ids_preview": [m[:16] for m in cycle_market_ids[:3]]}, "H2")
                if not cycle_market_ids:
                    run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
                    logger.warning(
                        "event=no_markets_to_process agent=executor run_trace_id=%s",
                        run_trace_id,
                    )
                    self._flush_metrics(now_ts)
                    self._record_decision_event(
                        decision="skip_cycle",
                        reason="no_markets",
                    )
                else:
                    cycle_id = f"cycle_{int(time.time() * 1000)}"
                    for market_id in cycle_market_ids:
                        self._process_market(
                            cycle_id=cycle_id,
                            market_id=market_id,
                            now_ts=now_ts,
                            risk_state=risk_state,
                            weights=weights,
                            min_conf=min_conf,
                            min_buffer_bps=min_buffer_bps,
                            max_slip=max_slip,
                        )
                    self._flush_metrics(now_ts)

        if hl_venue and self._hl_executor is not None:
            self._hl_executor.run_cycle()

    def _get_weights(self) -> LearnerWeights:
        try:
            data = self.redis_ops.hash_get(learner_weights_current())
            if data:
                return LearnerWeights.from_redis_hash(data)
        except Exception as e:
            logger.warning("[Executor] Failed to read learner weights: %s", e)
        return LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)

    def _record_decision_event(
        self,
        decision: str,
        reason: str,
        market_id: str | None = None,
        extra: dict[str, object] | None = None,
    ) -> None:
        """Append a decision event (trade taken or skipped) to executor:decisions stream.

        Fields are simple strings for easy inspection from CLI / dashboard.
        """
        fields: dict[str, str] = {
            "ts": str(int(time.time() * 1000)),
            "agent": self.AGENT_NAME,
            "decision": decision,
            "reason": reason,
        }
        if market_id is not None:
            fields["market_id"] = market_id
        if extra:
            for key, value in extra.items():
                if value is None:
                    continue
                fields[key] = str(value)
        try:
            self.redis_ops.stream_add(executor_decisions(), fields, maxlen=1000)
        except Exception as e:
            logger.warning("[Executor] Failed to write decision event: %s", e)

    def _write_settlement_latency(self, start_ms: int) -> None:
        """Write settlement latency (signal-read to decision) to sorted set (AC-L-03)."""
        latency_ms = int(time.monotonic() * 1000) - start_ms
        try:
            self.redis_ops.sorted_set_add(
                metrics_latency_settlement(), {str(latency_ms): time.time()}
            )
            self.redis_ops.sorted_set_trim(metrics_latency_settlement(), 1000)
        except Exception as e:
            logger.warning("[Executor] Settlement latency write failed: %s", e)

    def _process_market(
        self,
        cycle_id: str,
        market_id: str,
        now_ts: float,
        risk_state: RiskPortfolioState,
        weights: LearnerWeights,
        min_conf: float,
        min_buffer_bps: float,
        max_slip: float,
    ) -> None:
        settlement_start_ms = int(time.monotonic() * 1000)

        # Per-market cycle guard: skip if already traded within cycle_interval_sec
        try:
            if self.redis_ops.string_get(executor_last_trade(market_id)):
                _dbg("process_market skip", {"market_id": market_id[:16], "reason": "already_traded"}, "H2")
                logger.debug("[Executor] %s already traded this cycle — skip", market_id)
                self._record_decision_event(
                    decision="skip_market",
                    reason="already_traded",
                    market_id=market_id,
                )
                return
        except Exception:
            pass  # If we can't check, proceed

        # Paper-mode position guard: skip if a position is open awaiting settlement
        if self.config.executor.paper_mode and self._position_tracker.has_open(market_id):
            _dbg("process_market skip", {"market_id": market_id[:16], "reason": "open_position"}, "H2")
            logger.debug("[Executor] %s has open paper position — waiting for settlement", market_id)
            return

        ta_signal = self._read_ta_signal(market_id)
        narrative_signal = self._read_narrative_signal(market_id)
        calibration_bucket: Optional[int] = None
        try:
            ta_raw = self.redis_ops.hash_get(signal_ta(market_id))
            if ta_raw and "calibration_bucket" in ta_raw:
                calibration_bucket = int(ta_raw["calibration_bucket"])
        except Exception:
            calibration_bucket = None

        with self.latency_writer.track_stage(cycle_id, "executor_agent", "signal_fusion"):
            fuse_weights = weights
            if ta_signal is not None and getattr(self.config.learning, "per_setup_weights_enabled", True):
                setup_id = getattr(ta_signal, "setup_id", None)
                if setup_id:
                    try:
                        per_setup_data = self.redis_ops.hash_get(learner_weights_per_setup(setup_id))
                        if per_setup_data:
                            fuse_weights = LearnerWeights.from_redis_hash(per_setup_data)
                    except Exception:
                        pass
            fused = fuse_signal(ta_signal, narrative_signal, fuse_weights, min_conf)
        if fused.direction is None:
            _dbg("process_market abstain", {"market_id": market_id[:16], "confidence": fused.confidence, "min_conf": min_conf}, "H3")
            run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
            self._skipped_abstain += 1
            logger.warning(
                "event=signal_abstain market_id=%s confidence=%.3f run_trace_id=%s",
                market_id, fused.confidence, run_trace_id,
            )
            self._record_decision_event(
                decision="skip_market",
                reason="signal_abstain",
                market_id=market_id,
                extra={"confidence": fused.confidence, "min_conf": min_conf},
            )
            self._write_settlement_latency(settlement_start_ms)
            return

        if ta_signal is None:
            _dbg("process_market abstain", {"market_id": market_id[:16], "reason": "ta_signal_none"}, "H3")
            self._record_decision_event(
                decision="skip_market",
                reason="ta_signal_missing",
                market_id=market_id,
            )
            return
        with self.latency_writer.track_stage(cycle_id, "executor_agent", "order_validation"):
            if not passes_consumption_rule(ta_signal.ev_after_costs_bps, min_buffer_bps):
                _dbg("process_market consumption_fail", {"market_id": market_id[:16], "ev_bps": ta_signal.ev_after_costs_bps, "min_buffer_bps": min_buffer_bps}, "H4")
                reason = "ev_below_buffer"
                self._rejection_counts[reason] = self._rejection_counts.get(reason, 0) + 1
                self._metrics["reject_count"] = int(self._metrics["reject_count"]) + 1
                cycle_total = sum(self._rejection_counts.values())
                logger.warning(
                    "event=signal_rejected market_id=%s reason=%s ev_after_costs_bps=%.1f buffer=%.1f cycle_total=%d",
                    market_id, reason, ta_signal.ev_after_costs_bps, min_buffer_bps, cycle_total,
                )
                self._record_decision_event(
                    decision="skip_market",
                    reason="ev_below_buffer",
                    market_id=market_id,
                    extra={
                        "ev_after_costs_bps": ta_signal.ev_after_costs_bps,
                        "min_edge_buffer_bps": min_buffer_bps,
                    },
                )
                self._write_settlement_latency(settlement_start_ms)
                return

            estimated_slippage_pct = 0.0  # Paper: no real book; tests inject via mock
            if slippage_reject(estimated_slippage_pct, max_slip):
                self._metrics["reject_count"] = int(self._metrics["reject_count"]) + 1
                logger.warning(
                    "[Executor] %s slippage %.2f%% > max %.2f%% — reject",
                    market_id,
                    estimated_slippage_pct * 100,
                    max_slip * 100,
                )
                self._record_decision_event(
                    decision="skip_market",
                    reason="slippage_reject",
                    market_id=market_id,
                    extra={
                        "estimated_slippage_pct": estimated_slippage_pct,
                        "max_slippage_pct": max_slip,
                    },
                )
                self._write_settlement_latency(settlement_start_ms)
                return

        size = risk_state.max_size_pct * self._paper_capital_usd
        floor_usd = getattr(self.config.executor, "paper_dev_min_ticket_usd", 0.0)
        _dbg("process_market size", {"market_id": market_id[:16], "size": size, "max_size_pct": risk_state.max_size_pct, "floor_usd": floor_usd}, "H5")
        if (
            size <= 0
            and self.config.executor.paper_mode
            and risk_state.status == "approved"
            and floor_usd > 0
        ):
            size = floor_usd
            _dbg("process_market floor_applied", {"market_id": market_id[:16], "size": size}, "H5")
            logger.info(
                "event=min_ticket_floor_applied market_id=%s floor_usd=%.2f run_trace_id=%s",
                market_id, floor_usd, os.environ.get("RUN_TRACE_ID", "?"),
            )
        elif size <= 0:
            _dbg("process_market size_zero", {"market_id": market_id[:16], "max_size_pct": risk_state.max_size_pct}, "H5")
            run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
            self._skipped_size_zero += 1
            logger.warning(
                "event=size_zero_skip market_id=%s max_size_pct=%.6f run_trace_id=%s",
                market_id, risk_state.max_size_pct, run_trace_id,
            )
            self._record_decision_event(
                decision="skip_market",
                reason="size_zero",
                market_id=market_id,
                extra={"max_size_pct": risk_state.max_size_pct},
            )
            self._write_settlement_latency(settlement_start_ms)
            return

        with self.latency_writer.track_stage(cycle_id, "executor_agent", "execution"):
            result = self._place_with_retry(market_id, fused.direction, size, ta_signal.order_intent.value)
        self._write_settlement_latency(settlement_start_ms)
        if not result.success:
            logger.error("[Executor] %s place failed after retries: %s", market_id, result.error_message)
            self._alert_after_failure(market_id, result.error_message)
            self._record_decision_event(
                decision="skip_market",
                reason="place_failed",
                market_id=market_id,
                extra={"error": result.error_message or "unknown"},
            )
            return

        _dbg("process_market place_success", {"market_id": market_id[:16], "direction": fused.direction, "size": size}, "H5")
        logger.info("event=signal_accepted market_id=%s direction=%s", market_id, fused.direction)

        gas_usd = getattr(self.config.cost_model, "gas_usd_per_trade", 0.01)
        trade_id = f"{market_id}:{int(now_ts * 1000)}"

        if self.config.executor.paper_mode:
            entry_odds = self._read_market_mid(market_id) or ta_signal.probability
            # PR J: capture decision context at entry time
            _setup = getattr(ta_signal, "setup_id", "unknown")
            _hyp_ids = json.dumps([_setup])
            # Map bias (YES/NO/NEUTRAL) to float for storage: YES=+conf, NO=-conf, NEUTRAL=0
            _narr_bias_f: Optional[float] = None
            if narrative_signal:
                b = narrative_signal.bias
                c = narrative_signal.confidence
                if b == BIAS_YES:
                    _narr_bias_f = c
                elif b == BIAS_NO:
                    _narr_bias_f = -c
                elif b == BIAS_NEUTRAL:
                    _narr_bias_f = 0.0
            _lw_snap = json.dumps({"ta": weights.ta, "narrative": weights.narrative, "learner": weights.learner})
            position = PaperPosition(
                trade_id=trade_id,
                market_id=market_id,
                direction=fused.direction,
                size=size,
                entry_odds=entry_odds,
                entry_time=now_ts,
                time_horizon_sec=ta_signal.time_horizon_sec,
                time_in_trade_exit_sec=ta_signal.invalidations.time_in_trade_exit_sec,
                price_below=ta_signal.invalidations.price_below,
                price_above=ta_signal.invalidations.price_above,
                expected_cost_bps=ta_signal.expected_cost_bps,
                setup_id=_setup,
                order_intent=ta_signal.order_intent.value,
                gas_usd=gas_usd,
                hypothesis_ids=_hyp_ids,
                narrative_bias=_narr_bias_f,
                learner_weights_snapshot=_lw_snap,
                calibration_bucket=calibration_bucket,
            )
            self._position_tracker.store(position)
            pending_hash = {
                "trade_id": position.trade_id,
                "market_id": position.market_id,
                "direction": position.direction,
                "size": str(position.size),
                "entry_odds": str(position.entry_odds),
                "entry_time": str(position.entry_time),
                "setup_id": position.setup_id,
                "order_intent": position.order_intent,
                "status": "open",
            }
            try:
                self.redis_ops.hash_set(trade_pending(market_id), pending_hash)
                self.redis_ops.set_ttl(trade_pending(market_id), position.time_horizon_sec * 3)
            except Exception as e:
                logger.warning("[Executor] Failed to write trade:pending for %s: %s", market_id, e)
            self._orders_opened_this_cycle += 1
            self._metrics["fill_count"] = int(self._metrics["fill_count"]) + 1
            logger.info(
                "[Executor] Paper position opened %s dir=%s entry_odds=%.4f trade_id=%s",
                market_id, fused.direction, entry_odds, trade_id,
            )
            # Record trade decision at entry time with key context for later analysis.
            self._record_decision_event(
                decision="trade",
                reason="order_placed",
                market_id=market_id,
                extra={
                    "direction": fused.direction,
                    "size": size,
                    "entry_odds": entry_odds,
                    "setup_id": position.setup_id,
                    "probability": ta_signal.probability,
                    "confidence": fused.confidence,
                },
            )

        # Mark market as traded for this cycle; TTL = cycle_interval_sec
        try:
            cycle_ttl = int(self.config.system.cycle_interval_sec)
            self.redis_ops.string_set(executor_last_trade(market_id), "1", ttl=cycle_ttl)
        except Exception as e:
            logger.warning("[Executor] Failed to set cycle guard for %s: %s", market_id, e)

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
        assert self._venue_router is not None
        retry_max = self.config.executor.retry_max
        backoff_base = self.config.executor.retry_backoff_base_sec
        last_result: PlaceResult = PlaceResult(success=False, error_message="no attempt")
        order = UnifiedOrder(
            venue="polymarket",
            symbol=market_id,
            direction=direction,
            size=size,
            price=0.0,
            order_type=order_intent,
            signal_id=market_id,
        )
        for attempt in range(retry_max):
            if attempt > 0:
                self._metrics["retry_count"] = int(self._metrics["retry_count"]) + 1
            ore = self._venue_router.submit(order)
            if ore.filled:
                oid = f"poly-{market_id}-{int(time.time() * 1000)}"
                return PlaceResult(success=True, order_id=oid)
            last_result = PlaceResult(
                success=False,
                error_message=ore.reject_reason or "place_failed",
            )
            if attempt < retry_max - 1:
                time.sleep(backoff_base * (2 ** attempt))
        return last_result

    def _flush_metrics(self, now_ts: float) -> None:
        """Write in-memory metrics counters to executor:metrics Redis hash and emit cycle summary."""
        run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
        cycle_market_ids = self._market_ids or self._get_active_market_ids_from_redis()
        logger.info(
            "event=executor_cycle_complete run_trace_id=%s markets=%d "
            "orders_opened=%d settled=%d skipped_size_zero=%d skipped_abstain=%d "
            "total_fills=%d total_rejects=%d",
            run_trace_id,
            len(cycle_market_ids),
            self._orders_opened_this_cycle,
            self._settled_this_cycle,
            self._skipped_size_zero,
            self._skipped_abstain,
            int(self._metrics["fill_count"]),
            int(self._metrics["reject_count"]),
        )
        try:
            self.redis_ops.hash_set(executor_metrics(), {
                "fill_count": str(int(self._metrics["fill_count"])),
                "reject_count": str(int(self._metrics["reject_count"])),
                "slippage_sum_bps": str(float(self._metrics["slippage_sum_bps"])),
                "retry_count": str(int(self._metrics["retry_count"])),
                "last_updated_ts": str(now_ts),
            })
        except Exception as e:
            logger.warning("[Executor] Failed to flush metrics: %s", e)

    def _alert_after_failure(self, market_id: str, error_message: str | None) -> None:
        msg = (
            f"place failed for {market_id} after {self.config.executor.retry_max} "
            f"retries: {error_message or 'unknown'}"
        )
        logger.critical("[Executor] ALERT: %s", msg)
        LogAlertSender().send("executor_place_failure", msg)

    def _read_market_mid(self, market_id: str) -> Optional[float]:
        """Read current mid-price from Redis market odds hash."""
        try:
            data = self.redis_ops.hash_get(market_odds(market_id))
            if data and "mid" in data:
                return float(data["mid"])
        except Exception as e:
            logger.debug("[Executor] Could not read market odds for %s: %s", market_id, e)
        return None

    def _read_market_slug(self, market_id: str) -> Optional[str]:
        """Read market slug from Redis market odds hash (PR D: stable key for dashboard)."""
        try:
            data = self.redis_ops.hash_get(market_odds(market_id))
            if data and data.get("slug"):
                return str(data["slug"]).strip()
        except Exception as e:
            logger.debug("[Executor] Could not read market slug for %s: %s", market_id, e)
        return None

    def _settle_open_positions(self, now_ts: float) -> None:
        """Settlement phase: evaluate all open paper positions against current market odds."""
        active_ids = self._market_ids or self._get_active_market_ids_from_redis()
        for market_id in active_ids:
            position = self._position_tracker.load(market_id)
            if position is None:
                continue

            current_mid = self._read_market_mid(market_id)
            if current_mid is None:
                logger.warning(
                    "[Executor] Cannot settle %s — market odds unavailable; will retry next cycle",
                    market_id,
                )
                continue  # retain position; TTL provides eventual cleanup

            result = settle_paper_trade(
                entry_odds=position.entry_odds,
                direction=position.direction,
                current_mid=current_mid,
                entry_time=position.entry_time,
                now_ts=now_ts,
                price_below=position.price_below,
                price_above=position.price_above,
                time_in_trade_exit_sec=position.time_in_trade_exit_sec,
                time_horizon_sec=position.time_horizon_sec,
                expected_cost_bps=position.expected_cost_bps,
                gas_usd=position.gas_usd,
                position_size=position.size,
            )

            if result is None:
                # Hold: position within hold window; keep open, skip write/clear
                continue

            outcome, net_pnl, exit_code = result

            if current_mid == position.entry_odds:
                logger.warning(
                    "[Executor] Stale odds detected for %s: settlement mid %.4f == entry %.4f "
                    "(market price did not update during hold period)",
                    market_id, current_mid, position.entry_odds,
                )

            market_slug = self._read_market_slug(market_id)
            log = build_trade_log(
                market_id=market_id,
                direction=position.direction,
                size=position.size,
                outcome=outcome,
                pnl_pct=net_pnl,
                timestamp_placed=position.entry_time,
                expected_cost_bps=position.expected_cost_bps,
                realized_cost_bps=position.expected_cost_bps,
                order_intent=OrderIntent(position.order_intent),
                filled=True,
                timestamp_fill=now_ts,
                setup_id=position.setup_id,
                exit_reason_code=exit_code,
                gas_usd=position.gas_usd,
                llm_usd=0.0,
                market_slug=market_slug,
            )

            try:
                write_trade_log_to_redis(self.redis_ops, position.trade_id, log)
            except Exception as e:
                logger.error(
                    "[Executor] Failed to write trade log (Redis) for %s: %s — retaining position",
                    market_id, e,
                )
                continue  # do NOT clear — retry next cycle

            try:
                self.redis_ops.delete(trade_pending(market_id))
            except Exception as e:
                logger.warning("[Executor] Failed to delete trade:pending for %s: %s", market_id, e)

            # AC-M-02: increment per-market calibration bucket after settlement
            cal_bucket = getattr(position, "calibration_bucket", None)
            if (
                cal_bucket is not None
                and getattr(self.config.ta_agent, "ta_calibration_enabled", True)
            ):
                try:
                    cal_key = ta_calibration(market_id)
                    total_field = f"bucket_{cal_bucket}_total"
                    wins_field = f"bucket_{cal_bucket}_wins"
                    old_total = int(self.redis_ops.hash_get_field(cal_key, total_field) or "0")
                    old_wins = int(self.redis_ops.hash_get_field(cal_key, wins_field) or "0")
                    new_total = old_total + 1
                    new_wins = old_wins + (1 if outcome == TradeOutcome.WIN else 0)
                    window = max(1, int(getattr(self.config.ta_agent, "ta_calibration_window", 200)))
                    if new_total > window:
                        ratio = window / new_total
                        new_wins = round(new_wins * ratio)
                        new_total = window
                    self.redis_ops.hash_set(
                        cal_key,
                        {total_field: str(new_total), wins_field: str(new_wins)},
                    )
                except Exception as e:
                    logger.warning("[Executor] Calibration bucket update failed for %s: %s", market_id, e)

            # AC-L-04: write hypothesis_ids and outcome to hypothesis_outcomes table
            if self._storage_db is not None:
                try:
                    hyp_ids = getattr(position, "hypothesis_ids", None) or "[]"
                    pnl_usdc = net_pnl * position.size
                    self._storage_db.execute(
                        """INSERT INTO hypothesis_outcomes
                           (ts, cycle_id, hypothesis_ids, market_id, outcome, pnl_usdc)
                           VALUES (?,?,?,?,?,?)""",
                        (int(now_ts * 1000), position.trade_id, hyp_ids,
                         market_id, outcome.value, pnl_usdc),
                    )
                    self._storage_db.commit()
                except Exception as e:
                    logger.warning("[Executor] hypothesis_outcomes write failed: %s", e)

            self._position_tracker.clear(market_id)
            self._settled_this_cycle += 1
            logger.info(
                "[Executor] Paper settled %s outcome=%s pnl=%.4f exit=%s",
                market_id, outcome.value, net_pnl, exit_code.value,
            )

            if self._storage_db is not None:
                try:
                    write_trade_log_to_sqlite(
                        self._storage_db,
                        position.trade_id,
                        log,
                        simulated=True,
                        hypothesis_ids=getattr(position, "hypothesis_ids", None),
                        narrative_bias=getattr(position, "narrative_bias", None),
                        learner_weights_snapshot=getattr(position, "learner_weights_snapshot", None),
                    )
                except Exception as e:
                    logger.error("[Executor] Failed to write trade log (SQLite) for %s: %s", market_id, e)
