"""E2E scenario: a partial fill (filled=False, size>0) must NOT be misclassified as a clean full reject.

SCENARIO [polymarket/Executor fill-reject classification — MarketProcessor.place_with_retry]
    place_with_retry submits a $30 order. The venue fills $12 then rejects the $18 remainder,
    signalling this as OrderResult(filled=False, fill_price=0.55, size=12.0,
    reject_reason='slippage on remainder') — i.e. "order not fully filled, but $12 is live".
    The decomposed pipeline reaches this through process_market -> _submit_order ->
    place_with_retry (src/executor/market_processor.py:524-557).

SCENARIO-EXPECTED (the failure-safe contract):
    Because $12 actually filled, a REAL position exists at the venue. The SAFE behaviour is the
    inverse of the naive full-reject path: the system must NOT take the place_failed branch
    (_handle_place_failure at market_processor.py:163-164,390-398), which writes NO
    paper:position, NO trade:pending, records decision='skip_market'/reason='place_failed',
    and fires a failure alert — leaving an untracked $12 live position with no trade log =
    naked exposure the bot believes it does not hold. Correct handling: any filled_size > 0
    must open a position sized to filled_size AND record the rejected remainder as a separate
    reject reason/metric; only filled_size == 0 may take the clean no-trade path.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    place_with_retry branches SOLELY on `ore.filled` (the bool) at market_processor.py:548.
    `ore.size` is never inspected anywhere in the method (lines 524-557). A non-filled result
    with size>0 therefore yields PlaceResult(success=False, error_message=ore.reject_reason)
    exactly like a total zero-fill, and process_market routes it straight into
    _handle_place_failure (market_processor.py:163-164). So the $12 live position is dropped:
    no paper:position:{m}, no trade:pending:{m}, decision skip_market/place_failed, alert fired.
    OrderResult is a frozen dataclass carrying both `filled: bool` and `size: float`
    (src/adapters/types.py:48-53) — the size IS available, it is simply never read.
    The only existing place-failure test
    (tests/unit/test_executor_market_processor.py::TestPlacementFailureInPipeline
     ::test_alerts_records_skip_and_opens_nothing) uses _rejected() => size=0.0, a TOTAL
    zero-fill, so the filled=False & size>0 seam is entirely uncovered.

This module makes that coverage gap executable, following the pipeline_crash_stale_ttl pattern:
  * test_partial_fill_is_misclassified_as_full_reject — CHARACTERIZATION, GREEN on current
    (unsafe) behaviour: asserts the partial fill is dropped exactly like a clean reject.
  * test_partial_fill_should_open_position_sized_to_fill — xfail(strict=True): encodes the
    intended-correct failure-safe behaviour; it XPASSes (hard-fails the suite) the moment the
    seam is fixed, signalling the lock-in assertions above must be updated.

Track boundary respected: imports only from adapters / config / contracts / executor /
redis_layer — never venues, never domain.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager

import pytest

from adapters.types import OrderResult, UnifiedOrder
from adapters.venue_router import VenueExecutionRouter
from contracts import (
    InvalidationRules,
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
)
from executor import PaperPositionTracker, fuse_signal
from executor.market_context_reader import MarketContextReader
from executor.market_processor import CycleCounters, MarketProcessor
from redis_layer.keys import (
    executor_last_trade,
    paper_position,
    signal_ta,
    trade_pending,
)

MARKET_ID = "m1"
_COLD_WEIGHTS = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)

# The scenario's venue response: $12 filled, $18 remainder rejected. filled=False but size>0.
_PARTIAL_FILL = OrderResult(
    filled=False,
    fill_price=0.55,
    size=12.0,
    reject_reason="slippage on remainder",
)


# ---------------------------------------------------------------------------
# Fakes / recording shims — same seams MarketProcessor exposes to ExecutorAgent
# (mirrors tests/unit/test_executor_market_processor.py).
# ---------------------------------------------------------------------------

class _DecisionRecorder:
    """Captures record_decision_event(decision=, reason=, market_id=, extra=) calls."""

    def __init__(self) -> None:
        self.events: list[dict] = []

    def __call__(self, *, decision, reason, market_id=None, extra=None) -> None:
        self.events.append(
            {"decision": decision, "reason": reason, "market_id": market_id, "extra": extra or {}}
        )

    @property
    def reasons(self) -> list[str]:
        return [e["reason"] for e in self.events]

    def last(self) -> dict:
        return self.events[-1]


class _RecordingLatencyWriter:
    """Stand-in for LatencyWriter: a real context manager recording tracked stages."""

    def __init__(self) -> None:
        self.stages: list[str] = []

    @contextmanager
    def track_stage(self, cycle_id, agent_name, stage_name, metadata=None):
        self.stages.append(stage_name)
        yield


class _PartialFillAdapter:
    """Fake ExecutionAdapter returning the SAME partial-fill OrderResult on every attempt.

    A partial fill is a settled venue outcome, not a transient error, so the venue would not
    re-offer the remainder on retry; returning it on every attempt exercises the full
    retry_max loop in place_with_retry the same way a real persistent partial fill would.
    """

    def __init__(self, result: OrderResult) -> None:
        self._result = result
        self.submit_count = 0
        self.orders: list[UnifiedOrder] = []

    def submit_order(self, order: UnifiedOrder) -> OrderResult:
        self.submit_count += 1
        self.orders.append(order)
        return self._result

    def cancel_order(self, order_id: str) -> bool:  # pragma: no cover - protocol completeness
        return True

    def get_positions(self):  # pragma: no cover - protocol completeness
        return []


# ---------------------------------------------------------------------------
# Builders — real MarketContextReader + PaperPositionTracker on the redis_ops fixture
# ---------------------------------------------------------------------------

def _make_processor(redis_ops, config, adapter: _PartialFillAdapter):
    """Construct a MarketProcessor with real collaborators and recording shims.

    Returns (processor, decisions, alert_calls, counters, metrics, position_tracker).
    """
    config.executor.retry_backoff_base_sec = 0.0  # keep retries instant
    router = VenueExecutionRouter(["polymarket"])
    router.register("polymarket", adapter)
    position_tracker = PaperPositionTracker(redis_ops) if config.executor.paper_mode else None
    decisions = _DecisionRecorder()
    alert_calls: list[tuple] = []
    counters = CycleCounters()
    rejection_counts: dict[str, int] = {}
    metrics: dict[str, int | float] = {
        "fill_count": 0,
        "reject_count": 0,
        "slippage_sum_bps": 0.0,
        "retry_count": 0,
    }
    processor = MarketProcessor(
        config=config,
        redis_ops=redis_ops,
        context_reader=MarketContextReader(redis_ops),
        latency_writer=_RecordingLatencyWriter(),
        venue_router=router,
        position_tracker=position_tracker,
        paper_capital_usd=3000.0,  # 0.01 * 3000 = $30 intended order; venue fills only $12
        market_mid_reader=lambda _mid: 0.55,
        record_decision_event=decisions,
        write_settlement_latency=lambda _ms: None,
        alert_after_failure=lambda m, e: alert_calls.append((m, e)),
        counters=counters,
        rejection_counts=rejection_counts,
        metrics=metrics,
        fuse_fn=fuse_signal,
        data_fresh_check=lambda: True,
        logger=logging.getLogger("test.partial_fill"),
    )
    return processor, decisions, alert_calls, counters, metrics, position_tracker


def _seed_actionable_signal(redis_ops, market_id: str = MARKET_ID) -> None:
    """Seed a high-EV, high-confidence TA signal that clears every gate up to placement.

    Mirrors the seeding in tests/unit/test_executor_market_processor.py::_make_signal so the
    pipeline reaches _submit_order — the only seam under test.
    """
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.75,
        expected_edge_bps=300.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=250.0,
        expected_fill_prob=0.90,
        time_horizon_sec=300,
        invalidations=InvalidationRules(
            price_below=0.45, price_above=0.85, time_expiry_sec=600, time_in_trade_exit_sec=120
        ),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())


def _approved(max_size_pct: float = 0.01) -> RiskPortfolioState:
    return RiskPortfolioState(status="approved", max_size_pct=max_size_pct, reason="ok", timestamp=1.0)


def _drive(processor, market_id: str = MARKET_ID) -> None:
    processor.process_market(
        cycle_id="c1",
        market_id=market_id,
        now_ts=1_000.0,
        risk_state=_approved(max_size_pct=0.01),
        weights=_COLD_WEIGHTS,
        min_conf=0.58,
        min_buffer_bps=5.0,
        max_slip=0.01,
    )


class TestPartialFillNotFullReject:
    """A filled=False & size>0 venue result colliding with the binary `ore.filled` branch."""

    def test_partial_fill_is_misclassified_as_full_reject(self, default_config, redis_ops):
        """CHARACTERIZATION (GREEN on current unsafe behaviour).

        place_with_retry inspects only `ore.filled`; the $12 fill is invisible to it, so the
        partial fill is routed into _handle_place_failure exactly like a clean zero-fill
        reject — leaving the live $12 position completely untracked.
        """
        adapter = _PartialFillAdapter(_PARTIAL_FILL)
        processor, decisions, alert_calls, counters, metrics, tracker = _make_processor(
            redis_ops, default_config, adapter
        )
        _seed_actionable_signal(redis_ops)

        _drive(processor)

        # The pipeline reached placement and the venue was hit (every retry returns the partial).
        assert adapter.submit_count == default_config.executor.retry_max
        # The intended order size was $30 (0.01 * 3000 paper capital) — proving the venue
        # returned a PARTIAL fill ($12 of $30), not a full fill.
        assert adapter.orders[0].size == 30.0
        assert adapter.orders[0].direction == "YES"

        # --- The collision: classified as a clean full reject (the documented hazard) ---
        last = decisions.last()
        assert last["decision"] == "skip_market"
        assert last["reason"] == "place_failed"
        assert last["extra"]["error"] == "slippage on remainder"

        # A failure alert fired for a market that actually has a live $12 position.
        assert alert_calls == [(MARKET_ID, "slippage on remainder")]

        # NAKED EXPOSURE: the $12 fill is tracked NOWHERE.
        assert tracker is not None
        assert tracker.load(MARKET_ID) is None
        assert redis_ops.exists(paper_position(MARKET_ID)) is False
        assert redis_ops.hash_get(trade_pending(MARKET_ID)) == {}

        # No fill recorded, no order opened, market NOT marked traded (clean-reject semantics).
        assert metrics["fill_count"] == 0
        assert counters.orders_opened_this_cycle == 0
        assert redis_ops.string_get(executor_last_trade(MARKET_ID)) is None

        # And there is NO trade record of the partially-filled position anywhere in Redis.
        assert redis_ops.keys_scan("trade:log:*", count=20) == []

    @pytest.mark.xfail(
        reason=(
            "Coverage gap / failure-NOT-safe: MarketProcessor.place_with_retry "
            "(src/executor/market_processor.py:548) branches solely on `ore.filled`; `ore.size` "
            "is never inspected (lines 524-557). A partial fill OrderResult(filled=False, "
            "size=12.0) is therefore dropped into _handle_place_failure (market_processor.py:"
            "163-164,390-398) exactly like a clean zero-fill reject, writing NO paper:position / "
            "trade:pending and firing a failure alert — leaving an untracked live $12 venue "
            "position (naked exposure). Failure-safe handling requires any filled_size>0 to open "
            "a position sized to the actual fill. This xfail encodes that intended behaviour and "
            "XPASSes the moment the seam is fixed; the characterization test above must then be "
            "updated."
        ),
        strict=True,
    )
    def test_partial_fill_should_open_position_sized_to_fill(self, default_config, redis_ops):
        """Intended failure-safe behaviour: a $12 fill opens a $12 position; remainder is not a full reject."""
        adapter = _PartialFillAdapter(_PARTIAL_FILL)
        processor, decisions, alert_calls, counters, metrics, tracker = _make_processor(
            redis_ops, default_config, adapter
        )
        _seed_actionable_signal(redis_ops)

        _drive(processor)

        # SAFE: a real position exists at the venue, so the system must track it sized to the
        # actual fill ($12) and NOT take the clean place_failed/no-trade path.
        assert tracker is not None
        position = tracker.load(MARKET_ID)
        assert position is not None, "a partially-filled order must leave a tracked position"
        assert position.size == 12.0
        assert position.direction == "YES"
        assert redis_ops.exists(paper_position(MARKET_ID)) is True

        pending = redis_ops.hash_get(trade_pending(MARKET_ID))
        assert pending.get("status") == "open"
        assert pending.get("size") == "12.0"

        # The position is real, so the market is marked traded and a fill is counted.
        assert redis_ops.string_get(executor_last_trade(MARKET_ID)) == "1"
        assert metrics["fill_count"] == 1
        assert counters.orders_opened_this_cycle == 1

        # The rejected remainder must NOT masquerade as a clean full reject:
        # no place_failed decision and no spurious failure alert on a market that DID trade.
        assert "place_failed" not in decisions.reasons
        assert alert_calls == []
