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

from adapters.venue_router import VenueExecutionRouter
from config.schema import GlobalConfig
from contracts import (
    ExitReasonCode,
    LearnerWeights,
    OrderIntent,
    RiskPortfolioState,
    TradeOutcome,
)
from redis_layer.client import RedisClient
from redis_layer.keys import (
    executor_decisions,
    executor_metrics,
    learner_weights_current,
    market_odds,
    metrics_latency_settlement,
    pipeline_active_market_ids,
    pipeline_lifecycle,
    risk_portfolio,
    ta_calibration,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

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
from executor import (
    fuse_signal,
    PaperClobAdapter,
    ClobAdapter,
    PlaceResult,
    PaperPositionTracker,
    build_trade_log,
    write_trade_log_to_redis,
)
from executor.market_context_reader import MarketContextReader
from executor.market_processor import CycleCounters, MarketProcessor
from executor.paper_settlement import PaperSettlementService
from executor.poly_execution_adapter import PolymarketExecutionAdapter
from executor.trade_log_writer import write_trade_log_to_sqlite

logger = logging.getLogger(__name__)


def _invoke_fuse(*args, **kwargs):
    """Late-binding indirection to `fuse_signal` so test monkeypatches of the
    module attribute (`agents.executor_agent.fuse_signal`) are honoured at call
    time rather than captured when MarketProcessor is constructed."""
    return fuse_signal(*args, **kwargs)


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
    ) -> None:
        super().__init__(self.AGENT_NAME, config, redis_client)
        self._clob_adapter = clob_adapter  # None -> use Paper when paper_mode
        self._storage_db = storage_db  # Optional SQLite DatabaseManager for dual-write
        self._venue_router: VenueExecutionRouter | None = None
        self._settlement_service: PaperSettlementService | None = None
        self._market_processor: MarketProcessor | None = None
        self._market_ids: list[str] = []
        self._rejection_counts: dict[str, int] = {}
        self._cycle_counters = CycleCounters()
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

    def _initialize(self) -> None:
        try:
            self._initialize_core()
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize_core(self) -> None:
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
            self._settlement_service = PaperSettlementService(
                redis_ops=self.redis_ops,
                position_tracker=self._position_tracker,
                market_mid_reader=self._read_market_mid,
                market_slug_reader=self._read_market_slug,
                ta_calibration_enabled=getattr(self.config.ta_agent, "ta_calibration_enabled", True),
                ta_calibration_window=int(getattr(self.config.ta_agent, "ta_calibration_window", 200)),
                storage_db=self._storage_db,
            )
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

        self._market_processor = MarketProcessor(
            config=self.config,
            redis_ops=self.redis_ops,
            context_reader=MarketContextReader(self.redis_ops),
            latency_writer=self.latency_writer,
            venue_router=self._venue_router,
            position_tracker=self._position_tracker,
            paper_capital_usd=self._paper_capital_usd,
            market_mid_reader=self._read_market_mid,
            record_decision_event=self._record_decision_event,
            write_settlement_latency=self._write_settlement_latency,
            alert_after_failure=self._alert_after_failure,
            counters=self._cycle_counters,
            rejection_counts=self._rejection_counts,
            metrics=self._metrics,
            fuse_fn=_invoke_fuse,
            logger=logger,
        )

    def _cleanup(self) -> None:
        self._heartbeat.stop()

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

    # ------------------------------------------------------------------
    # run_cycle and its top-level orchestration helpers
    # ------------------------------------------------------------------

    def run_cycle(self) -> None:
        now_ts = time.time()
        if not self._lifecycle_allows_trading():
            return
        if not self._data_is_fresh():
            return
        if "polymarket" in self.config.trading.venues:
            self._run_polymarket_cycle(now_ts)

    def _lifecycle_allows_trading(self) -> bool:
        """Polymarket lifecycle gate — non-poly cycles always pass."""
        if "polymarket" not in self.config.trading.venues:
            return True
        ok = self._check_lifecycle()
        _dbg("run_cycle lifecycle", {"ok": ok}, "H1")
        return ok

    def _data_is_fresh(self) -> bool:
        """Shared data-staleness gate — applies before any venue leg."""
        try:
            stale_val = self.redis_ops.string_get(system_data_stale())
        except Exception as e:
            logger.error("[Executor] Redis read failed: %s", e)
            self._record_decision_event(
                decision="skip_cycle",
                reason="redis_error",
                extra={"stage": "system_data_stale", "error": str(e)},
            )
            return False
        _dbg("run_cycle staleness", {"stale_val": stale_val}, "H2")
        if stale_val == "1":
            logger.warning("[Executor] Data stale — skipping cycle")
            self._record_decision_event(decision="skip_cycle", reason="data_stale")
            return False
        return True

    def _run_polymarket_cycle(self, now_ts: float) -> None:
        if self.config.executor.paper_mode:
            self._settle_open_positions(now_ts)
        risk_state = self._load_risk_state()
        if risk_state is None:
            return
        if risk_state.status == "veto":
            self._handle_risk_veto(risk_state)
            return
        self._run_signal_processing_phase(now_ts, risk_state)

    def _load_risk_state(self) -> RiskPortfolioState | None:
        try:
            risk_data = self.redis_ops.hash_get(risk_portfolio())
        except Exception as e:
            logger.error("[Executor] Failed to read risk:portfolio: %s", e)
            self._record_decision_event(
                decision="skip_cycle",
                reason="risk_read_error",
                extra={"error": str(e)},
            )
            return None
        if not risk_data or "status" not in risk_data:
            logger.warning("[Executor] No risk:portfolio — skipping")
            self._record_decision_event(decision="skip_cycle", reason="risk_missing")
            return None
        try:
            return RiskPortfolioState.from_redis_hash(risk_data)
        except (KeyError, ValueError, AssertionError) as e:
            logger.warning("[Executor] Invalid risk:portfolio: %s", e)
            self._record_decision_event(
                decision="skip_cycle",
                reason="risk_invalid",
                extra={"error": str(e)},
            )
            return None

    def _handle_risk_veto(self, risk_state: RiskPortfolioState) -> None:
        logger.info("[Executor] Risk veto (%s) — no Polymarket orders", risk_state.reason)
        self._record_decision_event(
            decision="skip_cycle",
            reason="risk_veto",
            extra={"risk_reason": risk_state.reason},
        )

    def _run_signal_processing_phase(self, now_ts: float, risk_state: RiskPortfolioState) -> None:
        weights = self._get_weights()
        _dbg("run_cycle risk", {"status": risk_state.status, "max_size_pct": risk_state.max_size_pct}, "H2")
        min_conf = self.config.risk.min_confidence_threshold
        min_buffer_bps = self.config.playbook.min_edge_buffer_bps
        max_slip = self.config.liquidity.max_slippage_pct

        self._reset_cycle_counters()
        cycle_market_ids = self._market_ids or self._get_active_market_ids_from_redis()
        _dbg("run_cycle markets", {"count": len(cycle_market_ids), "ids_preview": [m[:16] for m in cycle_market_ids[:3]]}, "H2")
        if not cycle_market_ids:
            self._handle_no_markets(now_ts)
            return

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

    def _reset_cycle_counters(self) -> None:
        """Reset per-cycle accumulators; matches the original ordering (settlement count is wiped)."""
        self._cycle_counters.reset()
        self._settled_this_cycle = 0

    def _handle_no_markets(self, now_ts: float) -> None:
        run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
        logger.warning(
            "event=no_markets_to_process agent=executor run_trace_id=%s",
            run_trace_id,
        )
        self._flush_metrics(now_ts)
        self._record_decision_event(decision="skip_cycle", reason="no_markets")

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

    # ------------------------------------------------------------------
    # Per-market pipeline (delegated to MarketProcessor) and settlement
    # ------------------------------------------------------------------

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
        """Delegate the per-market pipeline to the composed MarketProcessor."""
        assert self._market_processor is not None
        self._market_processor.process_market(
            cycle_id=cycle_id,
            market_id=market_id,
            now_ts=now_ts,
            risk_state=risk_state,
            weights=weights,
            min_conf=min_conf,
            min_buffer_bps=min_buffer_bps,
            max_slip=max_slip,
        )

    def _place_with_retry(
        self,
        market_id: str,
        direction: str,
        size: float,
        order_intent: str,
    ) -> PlaceResult:
        """Delegate order placement (with retry) to the composed MarketProcessor."""
        assert self._market_processor is not None
        return self._market_processor.place_with_retry(market_id, direction, size, order_intent)

    def _settle_open_positions(self, now_ts: float) -> None:
        """Settlement phase: delegate per-position settlement to PaperSettlementService."""
        if self._settlement_service is None:
            return
        active_ids = self._market_ids or self._get_active_market_ids_from_redis()
        self._settled_this_cycle += self._settlement_service.settle_cycle(now_ts, active_ids)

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
            self._cycle_counters.orders_opened_this_cycle,
            self._settled_this_cycle,
            self._cycle_counters.skipped_size_zero,
            self._cycle_counters.skipped_abstain,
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
