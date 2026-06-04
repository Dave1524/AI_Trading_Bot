"""Per-market trading pipeline — lifted out of ExecutorAgent (Audit 2026-05-28 #2).

`MarketProcessor` owns the method chain that turns one market's signals into a
placed order: already-traded / open-position gates -> context collection ->
per-setup-weighted fusion -> actionability -> consumption + slippage ->
size resolution -> order submission -> paper position bookkeeping.

ExecutorAgent composes a `MarketProcessor` in `_initialize_core` and delegates
`_process_market` / `_place_with_retry` to it. Behaviour is identical to the
former inline implementation; collaborators (Redis ops, venue router, latency
writer, position tracker, mutable counters, the decision-event and
settlement-latency callbacks, and the `fuse_signal` callable) are injected so
the agent remains the single source of truth for shared state.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Callable, Optional

from adapters.types import UnifiedOrder
from adapters.venue_router import VenueExecutionRouter
from config.schema import GlobalConfig
from contracts import LearnerWeights, StrategySignal
from executor import FusedSignal, PaperPosition, PaperPositionTracker, PlaceResult
from executor.ev_rejector import check_ev_after_costs
from executor.market_context_reader import (
    MarketContext,
    MarketContextReader,
    narrative_bias_value,
    narrative_decision_id,
)
from executor.size_resolver import resolve_size
from executor.slippage_gate import check_slippage
from liquidity.checker import check_eligibility
from observability.latency_writer import LatencyWriter
from redis_layer.keys import (
    executor_last_trade,
    learner_weights_per_setup,
    trade_pending,
)
from redis_layer.operations import RedisOperations


# #region agent log
def _dbg(m: str, d: dict, h: str = "") -> None:
    try:
        log_path = os.environ.get("DEBUG_LOG_PATH")
        if not log_path:
            base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            log_path = os.path.join(base, ".cursor", "debug-bf3ced.log")
        p = {"sessionId": "bf3ced", "location": "market_processor.py", "message": m, "data": d, "timestamp": int(time.time() * 1000)}
        if h:
            p["hypothesisId"] = h
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a") as f:
            f.write(json.dumps(p) + "\n")
    except Exception:
        pass
# #endregion


DecisionEventRecorder = Callable[..., None]
SettlementLatencyWriter = Callable[[int], None]
FailureAlerter = Callable[[str, Optional[str]], None]
MidReader = Callable[[str], Optional[float]]
FuseSignalFn = Callable[..., FusedSignal]
DataFreshCheck = Callable[[], bool]


@dataclass
class CycleCounters:
    """Per-cycle scalar accumulators shared by reference with ExecutorAgent.

    Held in a mutable object (not bare ints) so the agent's `_flush_metrics`
    observes increments the processor makes during `_process_market`.
    """

    skipped_size_zero: int = 0
    skipped_abstain: int = 0
    orders_opened_this_cycle: int = 0

    def reset(self) -> None:
        self.skipped_size_zero = 0
        self.skipped_abstain = 0
        self.orders_opened_this_cycle = 0


class MarketProcessor:
    """Runs the full per-market pipeline for a single market id."""

    def __init__(
        self,
        *,
        config: GlobalConfig,
        redis_ops: RedisOperations,
        context_reader: MarketContextReader,
        latency_writer: LatencyWriter,
        venue_router: VenueExecutionRouter,
        position_tracker: PaperPositionTracker | None,
        paper_capital_usd: float,
        market_mid_reader: MidReader,
        record_decision_event: DecisionEventRecorder,
        write_settlement_latency: SettlementLatencyWriter,
        alert_after_failure: FailureAlerter,
        counters: CycleCounters,
        rejection_counts: dict[str, int],
        metrics: dict[str, int | float],
        fuse_fn: FuseSignalFn,
        data_fresh_check: DataFreshCheck,
        logger: logging.Logger,
    ) -> None:
        self._config = config
        self._redis_ops = redis_ops
        self._context_reader = context_reader
        self._latency_writer = latency_writer
        self._venue_router = venue_router
        self._position_tracker = position_tracker
        self._paper_capital_usd = paper_capital_usd
        self._read_market_mid = market_mid_reader
        self._record_decision_event = record_decision_event
        self._write_settlement_latency = write_settlement_latency
        self._alert_after_failure = alert_after_failure
        self._counters = counters
        self._rejection_counts = rejection_counts
        self._metrics = metrics
        self._fuse_fn = fuse_fn
        self._data_fresh_check = data_fresh_check
        self._logger = logger

    # ------------------------------------------------------------------
    # _process_market and its per-market gates
    # ------------------------------------------------------------------

    def process_market(
        self,
        cycle_id: str,
        market_id: str,
        now_ts: float,
        risk_state,
        weights: LearnerWeights,
        min_conf: float,
        min_buffer_bps: float,
        max_slip: float,
    ) -> bool:
        """Run the full per-market pipeline for one market id.

        Returns ``False`` ONLY when a mid-cycle data-staleness flip is detected
        (the caller must halt the remaining cycle); ``True`` in all other cases
        (traded or per-market skip).
        """
        settlement_start_ms = int(time.monotonic() * 1000)
        if self._market_already_traded(market_id):
            return True
        if self._paper_position_open(market_id):
            return True
        market_ctx = self._context_reader.collect(market_id)
        if not self._data_fresh_check():
            self._logger.warning(
                "[Executor] Data went stale mid-cycle — halting before placing %s", market_id
            )
            return False
        fused = self._fuse_with_per_setup_weights(cycle_id, market_ctx, weights, min_conf)
        if not self._is_signal_actionable(market_id, market_ctx, fused, min_conf, settlement_start_ms):
            return True
        ta_signal = market_ctx.ta_signal  # non-None per _is_signal_actionable
        assert ta_signal is not None  # narrow type for mypy
        if not self._passes_order_validation(cycle_id, market_id, ta_signal, min_buffer_bps, max_slip, settlement_start_ms):
            return True
        size = self._resolve_position_size(market_id, risk_state, settlement_start_ms)
        if size is None:
            return True
        # issue #18: per-market liquidity guard — block illiquid markets that inherited a
        # global approval derived from a different, liquid market.
        size = self._apply_liquidity_guard(market_id, market_ctx, size, settlement_start_ms)
        if size is None:
            return True
        result = self._submit_order(cycle_id, market_id, fused.direction, size, ta_signal.order_intent.value)
        self._write_settlement_latency(settlement_start_ms)
        if not result.success:
            self._handle_place_failure(market_id, result)
            return True
        _dbg("process_market place_success", {"market_id": market_id[:16], "direction": fused.direction, "size": size}, "H5")
        self._handle_successful_placement(market_id, now_ts, fused, ta_signal, market_ctx, weights, size)
        self._mark_market_traded(market_id)
        return True

    def _market_already_traded(self, market_id: str) -> bool:
        try:
            if self._redis_ops.string_get(executor_last_trade(market_id)):
                _dbg("process_market skip", {"market_id": market_id[:16], "reason": "already_traded"}, "H2")
                self._logger.debug("[Executor] %s already traded this cycle — skip", market_id)
                self._record_decision_event(
                    decision="skip_market",
                    reason="already_traded",
                    market_id=market_id,
                )
                return True
        except Exception:
            pass  # If we can't check, proceed
        return False

    def _paper_position_open(self, market_id: str) -> bool:
        if not self._config.executor.paper_mode:
            return False
        if not self._position_tracker.has_open(market_id):
            return False
        _dbg("process_market skip", {"market_id": market_id[:16], "reason": "open_position"}, "H2")
        self._logger.debug("[Executor] %s has open paper position — waiting for settlement", market_id)
        return True

    def _fuse_with_per_setup_weights(
        self,
        cycle_id: str,
        market_ctx: MarketContext,
        weights: LearnerWeights,
        min_conf: float,
    ) -> FusedSignal:
        with self._latency_writer.track_stage(cycle_id, "executor_agent", "signal_fusion"):
            effective_weights = self._select_effective_weights(market_ctx.ta_signal, weights)
            return self._fuse_fn(market_ctx.ta_signal, market_ctx.narrative_signal, effective_weights, min_conf)

    def _select_effective_weights(
        self, ta_signal: StrategySignal | None, fallback: LearnerWeights
    ) -> LearnerWeights:
        if ta_signal is None:
            return fallback
        if not getattr(self._config.learning, "per_setup_weights_enabled", True):
            return fallback
        setup_id = getattr(ta_signal, "setup_id", None)
        if not setup_id:
            return fallback
        return self._load_per_setup_weights(setup_id) or fallback

    def _load_per_setup_weights(self, setup_id: str) -> LearnerWeights | None:
        try:
            data = self._redis_ops.hash_get(learner_weights_per_setup(setup_id))
            if data:
                return LearnerWeights.from_redis_hash(data)
        except Exception:
            return None
        return None

    def _is_signal_actionable(
        self,
        market_id: str,
        market_ctx: MarketContext,
        fused: FusedSignal,
        min_conf: float,
        settlement_start_ms: int,
    ) -> bool:
        if fused.direction is None:
            self._handle_signal_abstain(market_id, fused, min_conf, settlement_start_ms)
            return False
        if market_ctx.ta_signal is None:
            _dbg("process_market abstain", {"market_id": market_id[:16], "reason": "ta_signal_none"}, "H3")
            self._record_decision_event(
                decision="skip_market",
                reason="ta_signal_missing",
                market_id=market_id,
            )
            return False
        return True

    def _handle_signal_abstain(
        self,
        market_id: str,
        fused: FusedSignal,
        min_conf: float,
        settlement_start_ms: int,
    ) -> None:
        _dbg("process_market abstain", {"market_id": market_id[:16], "confidence": fused.confidence, "min_conf": min_conf}, "H3")
        run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
        self._counters.skipped_abstain += 1
        self._logger.warning(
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

    def _passes_order_validation(
        self,
        cycle_id: str,
        market_id: str,
        ta_signal: StrategySignal,
        min_buffer_bps: float,
        max_slip: float,
        settlement_start_ms: int,
    ) -> bool:
        with self._latency_writer.track_stage(cycle_id, "executor_agent", "order_validation"):
            return (
                self._check_consumption(market_id, ta_signal, min_buffer_bps, settlement_start_ms)
                and self._check_slippage(market_id, max_slip, settlement_start_ms)
            )

    def _check_consumption(
        self,
        market_id: str,
        ta_signal: StrategySignal,
        min_buffer_bps: float,
        settlement_start_ms: int,
    ) -> bool:
        rejection = check_ev_after_costs(ta_signal.ev_after_costs_bps, min_buffer_bps)
        if rejection is None:
            return True
        reason, extra = rejection
        _dbg("process_market consumption_fail", {"market_id": market_id[:16], "ev_bps": ta_signal.ev_after_costs_bps, "min_buffer_bps": min_buffer_bps}, "H4")
        self._rejection_counts[reason] = self._rejection_counts.get(reason, 0) + 1
        self._metrics["reject_count"] = int(self._metrics["reject_count"]) + 1
        cycle_total = sum(self._rejection_counts.values())
        self._logger.warning(
            "event=signal_rejected market_id=%s reason=%s ev_after_costs_bps=%.1f buffer=%.1f cycle_total=%d",
            market_id, reason, ta_signal.ev_after_costs_bps, min_buffer_bps, cycle_total,
        )
        self._record_decision_event(
            decision="skip_market",
            reason=reason,
            market_id=market_id,
            extra=extra,
        )
        self._write_settlement_latency(settlement_start_ms)
        return False

    def _check_slippage(
        self,
        market_id: str,
        max_slip: float,
        settlement_start_ms: int,
    ) -> bool:
        estimated_slippage_pct = 0.0  # Paper: no real book; tests inject via mock
        rejection = check_slippage(estimated_slippage_pct, max_slip)
        if rejection is None:
            return True
        reason, extra = rejection
        self._metrics["reject_count"] = int(self._metrics["reject_count"]) + 1
        self._logger.warning(
            "[Executor] %s slippage %.2f%% > max %.2f%% — reject",
            market_id,
            estimated_slippage_pct * 100,
            max_slip * 100,
        )
        self._record_decision_event(
            decision="skip_market",
            reason=reason,
            market_id=market_id,
            extra=extra,
        )
        self._write_settlement_latency(settlement_start_ms)
        return False

    def _resolve_position_size(
        self,
        market_id: str,
        risk_state,
        settlement_start_ms: int,
    ) -> float | None:
        floor_usd = getattr(self._config.executor, "paper_dev_min_ticket_usd", 0.0)
        resolution = resolve_size(
            max_size_pct=risk_state.max_size_pct,
            paper_capital_usd=self._paper_capital_usd,
            paper_mode=self._config.executor.paper_mode,
            risk_status=risk_state.status,
            floor_usd=floor_usd,
        )
        _dbg("process_market size", {"market_id": market_id[:16], "size": resolution.size_usd, "max_size_pct": risk_state.max_size_pct, "floor_usd": floor_usd}, "H5")
        if resolution.floor_applied:
            _dbg("process_market floor_applied", {"market_id": market_id[:16], "size": resolution.size_usd}, "H5")
            self._logger.info(
                "event=min_ticket_floor_applied market_id=%s floor_usd=%.2f run_trace_id=%s",
                market_id, floor_usd, os.environ.get("RUN_TRACE_ID", "?"),
            )
        if resolution.rejection is None:
            return resolution.size_usd
        reason, extra = resolution.rejection
        _dbg("process_market size_zero", {"market_id": market_id[:16], "max_size_pct": risk_state.max_size_pct}, "H5")
        run_trace_id = os.environ.get("RUN_TRACE_ID", "?")
        self._counters.skipped_size_zero += 1
        self._logger.warning(
            "event=size_zero_skip market_id=%s max_size_pct=%.6f run_trace_id=%s",
            market_id, risk_state.max_size_pct, run_trace_id,
        )
        self._record_decision_event(
            decision="skip_market",
            reason=reason,
            market_id=market_id,
            extra=extra,
        )
        self._write_settlement_latency(settlement_start_ms)
        return None

    def _apply_liquidity_guard(
        self,
        market_id: str,
        market_ctx: MarketContext,
        size: float,
        settlement_start_ms: int,
    ) -> float | None:
        """Block a market whose own liquidity snapshot fails check_eligibility (issue #18).

        Lenient when no snapshot is seeded (the data pipeline writes it in prod; many tests
        do not) so trading is preserved; rejects ONLY when a present snapshot fails the floor /
        impact checks. Size is never capped here — risk already applied the liquidity cap.
        """
        if market_ctx.liquidity is None:
            self._logger.debug("[Executor] %s no liquidity snapshot — guard lenient", market_id)
            return size
        result = check_eligibility(
            market_ctx.liquidity, size, self._config.liquidity, market_id=market_id
        )
        if result.allowed:
            return size
        _dbg("process_market liquidity_block", {"market_id": market_id[:16], "size": size, "detail": result.reason}, "H6")
        self._record_decision_event(
            decision="skip_market",
            reason="liquidity",
            market_id=market_id,
            extra={
                "detail": result.reason,
                "available_liquidity_usd": market_ctx.liquidity.available_liquidity_usd,
            },
        )
        self._write_settlement_latency(settlement_start_ms)
        return None

    def _submit_order(
        self,
        cycle_id: str,
        market_id: str,
        direction: str,
        size: float,
        order_intent: str,
    ) -> PlaceResult:
        with self._latency_writer.track_stage(cycle_id, "executor_agent", "execution"):
            return self.place_with_retry(market_id, direction, size, order_intent)

    def _handle_place_failure(self, market_id: str, result: PlaceResult) -> None:
        self._logger.error("[Executor] %s place failed after retries: %s", market_id, result.error_message)
        self._alert_after_failure(market_id, result.error_message)
        self._record_decision_event(
            decision="skip_market",
            reason="place_failed",
            market_id=market_id,
            extra={"error": result.error_message or "unknown"},
        )

    def _handle_successful_placement(
        self,
        market_id: str,
        now_ts: float,
        fused: FusedSignal,
        ta_signal: StrategySignal,
        market_ctx: MarketContext,
        weights: LearnerWeights,
        size: float,
    ) -> None:
        self._logger.info("event=signal_accepted market_id=%s direction=%s", market_id, fused.direction)
        if self._config.executor.paper_mode:
            self._open_paper_position(market_id, now_ts, fused, ta_signal, market_ctx, weights, size)

    def _open_paper_position(
        self,
        market_id: str,
        now_ts: float,
        fused: FusedSignal,
        ta_signal: StrategySignal,
        market_ctx: MarketContext,
        weights: LearnerWeights,
        size: float,
    ) -> None:
        gas_usd = getattr(self._config.cost_model, "gas_usd_per_trade", 0.01)
        trade_id = f"{market_id}:{int(now_ts * 1000)}"
        entry_odds = self._read_market_mid(market_id) or ta_signal.probability
        position = self._build_paper_position(
            trade_id=trade_id,
            market_id=market_id,
            now_ts=now_ts,
            fused=fused,
            ta_signal=ta_signal,
            market_ctx=market_ctx,
            weights=weights,
            size=size,
            entry_odds=entry_odds,
            gas_usd=gas_usd,
        )
        self._position_tracker.store(position)
        self._write_trade_pending(market_id, position)
        self._counters.orders_opened_this_cycle += 1
        self._metrics["fill_count"] = int(self._metrics["fill_count"]) + 1
        self._logger.info(
            "[Executor] Paper position opened %s dir=%s entry_odds=%.4f trade_id=%s",
            market_id, fused.direction, entry_odds, trade_id,
        )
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

    def _build_paper_position(
        self,
        *,
        trade_id: str,
        market_id: str,
        now_ts: float,
        fused: FusedSignal,
        ta_signal: StrategySignal,
        market_ctx: MarketContext,
        weights: LearnerWeights,
        size: float,
        entry_odds: float,
        gas_usd: float,
    ) -> PaperPosition:
        setup_id = getattr(ta_signal, "setup_id", "unknown")
        # Story 227: capture the narrative LLM decision_id(s) that influenced this
        # trade so settlement can attribute realized PnL back. Derived from the
        # signal's OWN timestamp (NOT entry_time) so it is byte-equal to the
        # call-record id minted by analyze_sentiment. A NEUTRAL signal still counts
        # (it is a real LLM decision); the helper returns None only when no signal.
        decision_id = narrative_decision_id(market_id, market_ctx.narrative_signal)
        decision_ids = json.dumps([decision_id]) if decision_id is not None else None
        return PaperPosition(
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
            setup_id=setup_id,
            order_intent=ta_signal.order_intent.value,
            gas_usd=gas_usd,
            hypothesis_ids=json.dumps([setup_id]),
            narrative_bias=narrative_bias_value(market_ctx.narrative_signal),
            learner_weights_snapshot=json.dumps(
                {"ta": weights.ta, "narrative": weights.narrative, "learner": weights.learner}
            ),
            calibration_bucket=market_ctx.calibration_bucket,
            decision_ids=decision_ids,
        )

    def _write_trade_pending(self, market_id: str, position: PaperPosition) -> None:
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
            self._redis_ops.hash_set(trade_pending(market_id), pending_hash)
            self._redis_ops.set_ttl(trade_pending(market_id), position.time_horizon_sec * 3)
        except Exception as e:
            self._logger.warning("[Executor] Failed to write trade:pending for %s: %s", market_id, e)

    def _mark_market_traded(self, market_id: str) -> None:
        try:
            cycle_ttl = int(self._config.system.cycle_interval_sec)
            self._redis_ops.string_set(executor_last_trade(market_id), "1", ttl=cycle_ttl)
        except Exception as e:
            self._logger.warning("[Executor] Failed to set cycle guard for %s: %s", market_id, e)

    def place_with_retry(
        self,
        market_id: str,
        direction: str,
        size: float,
        order_intent: str,
    ) -> PlaceResult:
        assert self._venue_router is not None
        retry_max = self._config.executor.retry_max
        backoff_base = self._config.executor.retry_backoff_base_sec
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
