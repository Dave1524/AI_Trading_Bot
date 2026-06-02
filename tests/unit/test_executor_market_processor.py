"""Unit tests for MarketProcessor — the per-market trading pipeline seam.

Follows the test_executor_paper_settlement.py pattern: real internal collaborators
(`MarketContextReader`, `PaperPositionTracker`, `VenueExecutionRouter`) backed by the
`redis_ops` fixture from conftest.py, with the injected callbacks (`record_decision_event`,
`write_settlement_latency`, `alert_after_failure`, `fuse_fn`, `market_mid_reader`) replaced
by recording shims — exactly the seams MarketProcessor exposes for ExecutorAgent.

Each gate is driven through the public `process_market`; `place_with_retry` is exercised
directly. The venue boundary is a fake `ExecutionAdapter` returning programmed `OrderResult`s.
"""

from __future__ import annotations

import ast
import json
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from adapters.types import OrderResult, UnifiedOrder
from adapters.venue_router import VenueExecutionRouter
from contracts import (
    InvalidationRules,
    LearnerWeights,
    LiquiditySnapshot,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
)
from executor import FusedSignal, PaperPosition, PaperPositionTracker, fuse_signal
from executor.market_context_reader import MarketContextReader
from executor.market_processor import CycleCounters, MarketProcessor
from redis_layer.keys import (
    executor_last_trade,
    learner_weights_per_setup,
    market_liquidity,
    paper_position,
    signal_ta,
    trade_pending,
)

_COLD_WEIGHTS = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)


# ---------------------------------------------------------------------------
# Recording shims for the injected collaborators
# ---------------------------------------------------------------------------

class _DecisionRecorder:
    """Captures `record_decision_event(decision=, reason=, market_id=, extra=)` calls."""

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
    """Stand-in for LatencyWriter: a real context manager that records tracked stages."""

    def __init__(self) -> None:
        self.stages: list[str] = []

    @contextmanager
    def track_stage(self, cycle_id, agent_name, stage_name, metadata=None):
        self.stages.append(stage_name)
        yield


class _ProgrammedExecutionAdapter:
    """Fake ExecutionAdapter: returns queued OrderResults then a default; records submits."""

    def __init__(self, *, results=None, default: OrderResult) -> None:
        self._queue = list(results or [])
        self._default = default
        self.submit_count = 0
        self.orders: list[UnifiedOrder] = []

    def submit_order(self, order: UnifiedOrder) -> OrderResult:
        self.submit_count += 1
        self.orders.append(order)
        return self._queue.pop(0) if self._queue else self._default

    def cancel_order(self, order_id: str) -> bool:  # pragma: no cover - protocol completeness
        return True

    def get_positions(self):  # pragma: no cover - protocol completeness
        return []


class _RecordingFuse:
    """Stand-in for fuse_signal: records args, returns a fixed FusedSignal."""

    def __init__(self, result: FusedSignal) -> None:
        self.result = result
        self.calls: list[dict] = []

    def __call__(self, ta_signal, narrative_signal, weights, min_conf) -> FusedSignal:
        self.calls.append(
            {"ta_signal": ta_signal, "narrative": narrative_signal, "weights": weights, "min_conf": min_conf}
        )
        return self.result


def _filled(size: float = 10.0) -> OrderResult:
    return OrderResult(filled=True, fill_price=0.5, size=size, reject_reason=None)


def _rejected(reason: str) -> OrderResult:
    return OrderResult(filled=False, fill_price=None, size=0.0, reject_reason=reason)


def _adapter(*, results=None, default: OrderResult | None = None) -> _ProgrammedExecutionAdapter:
    return _ProgrammedExecutionAdapter(results=results, default=default or _filled())


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

@dataclass
class _ProcessorCtx:
    """Bundle of the processor and every observable shim, for test assertions."""

    processor: MarketProcessor
    decisions: _DecisionRecorder
    latency: _RecordingLatencyWriter
    settlement_calls: list[int]
    alert_calls: list[tuple]
    counters: CycleCounters
    rejection_counts: dict[str, int]
    metrics: dict[str, int | float]
    adapter: _ProgrammedExecutionAdapter
    position_tracker: PaperPositionTracker | None


def _make_processor(
    redis_ops,
    config,
    *,
    fuse_fn=None,
    adapter: _ProgrammedExecutionAdapter | None = None,
    market_mid: float | None = 0.55,
    paper_capital_usd: float = 1000.0,
    data_fresh_check=None,
) -> _ProcessorCtx:
    config.executor.retry_backoff_base_sec = 0.0  # keep retry tests instant
    adapter = adapter or _adapter()
    router = VenueExecutionRouter(["polymarket"])
    router.register("polymarket", adapter)
    position_tracker = PaperPositionTracker(redis_ops) if config.executor.paper_mode else None
    decisions = _DecisionRecorder()
    latency = _RecordingLatencyWriter()
    settlement_calls: list[int] = []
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
        latency_writer=latency,
        venue_router=router,
        position_tracker=position_tracker,
        paper_capital_usd=paper_capital_usd,
        market_mid_reader=lambda _mid: market_mid,
        record_decision_event=decisions,
        write_settlement_latency=settlement_calls.append,
        alert_after_failure=lambda m, e: alert_calls.append((m, e)),
        counters=counters,
        rejection_counts=rejection_counts,
        metrics=metrics,
        fuse_fn=fuse_fn or fuse_signal,
        data_fresh_check=data_fresh_check or (lambda: True),
        logger=logging.getLogger("test.market_processor"),
    )
    return _ProcessorCtx(
        processor=processor,
        decisions=decisions,
        latency=latency,
        settlement_calls=settlement_calls,
        alert_calls=alert_calls,
        counters=counters,
        rejection_counts=rejection_counts,
        metrics=metrics,
        adapter=adapter,
        position_tracker=position_tracker,
    )


def _make_signal(
    *,
    direction: str = "YES",
    probability: float = 0.65,
    confidence: float = 0.75,
    ev_after_costs_bps: float = 250.0,
    setup_id: str = "wyckoff_spring",
) -> StrategySignal:
    return StrategySignal(
        market_state=MarketState.RANGE,
        setup_id=setup_id,
        direction=direction,
        probability=probability,
        confidence=confidence,
        expected_edge_bps=ev_after_costs_bps + 50.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=ev_after_costs_bps,
        expected_fill_prob=0.90,
        time_horizon_sec=300,
        invalidations=InvalidationRules(
            price_below=0.45, price_above=0.85, time_expiry_sec=600, time_in_trade_exit_sec=120
        ),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )


def _seed_ta(redis_ops, market_id: str, signal: StrategySignal) -> None:
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())


def _approved(max_size_pct: float = 0.01) -> RiskPortfolioState:
    return RiskPortfolioState(status="approved", max_size_pct=max_size_pct, reason="ok", timestamp=1.0)


def _open_position(market_id: str) -> PaperPosition:
    return PaperPosition(
        trade_id=f"{market_id}:1",
        market_id=market_id,
        direction="YES",
        size=10.0,
        entry_odds=0.55,
        entry_time=1.0,
        time_horizon_sec=300,
        time_in_trade_exit_sec=120,
        price_below=None,
        price_above=None,
        expected_cost_bps=0.0,
        setup_id="wyckoff_spring",
        order_intent="MAKER_LIMIT",
        gas_usd=0.0,
    )


def _run_market(
    ctx: _ProcessorCtx,
    market_id: str = "m1",
    *,
    risk_state: RiskPortfolioState | None = None,
    weights: LearnerWeights | None = None,
    min_conf: float = 0.58,
    min_buffer_bps: float = 5.0,
    max_slip: float = 0.01,
    now_ts: float = 1_000.0,
    cycle_id: str = "c1",
) -> bool:
    return ctx.processor.process_market(
        cycle_id=cycle_id,
        market_id=market_id,
        now_ts=now_ts,
        risk_state=risk_state or _approved(),
        weights=weights or _COLD_WEIGHTS,
        min_conf=min_conf,
        min_buffer_bps=min_buffer_bps,
        max_slip=max_slip,
    )


# ---------------------------------------------------------------------------
# Gates: each short-circuits process_market before an order is placed
# ---------------------------------------------------------------------------

class TestAlreadyTradedGate:
    def test_already_traded_short_circuits(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config)
        redis_ops.string_set(executor_last_trade("m1"), "1")
        _seed_ta(redis_ops, "m1", _make_signal())

        _run_market(ctx, "m1")

        assert ctx.decisions.last() == {
            "decision": "skip_market",
            "reason": "already_traded",
            "market_id": "m1",
            "extra": {},
        }
        assert ctx.adapter.submit_count == 0
        assert ctx.counters.orders_opened_this_cycle == 0


class TestOpenPositionGate:
    def test_open_paper_position_short_circuits_silently(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config)
        # Pre-existing open position for this market — pipeline waits for settlement.
        ctx.position_tracker.store(_open_position("m1"))
        _seed_ta(redis_ops, "m1", _make_signal())

        _run_market(ctx, "m1")

        # The open-position gate logs but records no decision event and places nothing.
        assert ctx.decisions.events == []
        assert ctx.adapter.submit_count == 0


class TestSignalActionability:
    def test_abstain_records_and_increments_counter(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config)
        # confidence 0.50 <= min_conf 0.58 → fuse abstains (direction None).
        _seed_ta(redis_ops, "m1", _make_signal(confidence=0.50))

        _run_market(ctx, "m1", min_conf=0.58)

        event = ctx.decisions.last()
        assert event["reason"] == "signal_abstain"
        assert event["extra"]["confidence"] == 0.50
        assert event["extra"]["min_conf"] == 0.58
        assert ctx.counters.skipped_abstain == 1
        assert ctx.settlement_calls  # latency written on the abstain path
        assert ctx.adapter.submit_count == 0

    def test_ta_signal_missing_records_skip(self, default_config, redis_ops):
        # No TA signal in Redis, but an injected fuse_fn yields a direction anyway —
        # exercises the defensive `ta_signal is None` branch of _is_signal_actionable.
        fuse = _RecordingFuse(FusedSignal(direction="YES", confidence=0.9, probability=0.6))
        ctx = _make_processor(redis_ops, default_config, fuse_fn=fuse)

        _run_market(ctx, "m1")

        assert ctx.decisions.last()["reason"] == "ta_signal_missing"
        assert ctx.counters.skipped_abstain == 0  # abstain handler not taken
        assert ctx.settlement_calls == []  # this branch does not write settlement latency
        assert ctx.adapter.submit_count == 0


class TestConsumptionGate:
    def test_low_ev_rejected_below_buffer(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config)
        _seed_ta(redis_ops, "m1", _make_signal(ev_after_costs_bps=1.0))

        _run_market(ctx, "m1", min_buffer_bps=5.0)

        event = ctx.decisions.last()
        assert event["reason"] == "ev_below_buffer"
        assert event["extra"]["ev_after_costs_bps"] == 1.0
        assert event["extra"]["min_edge_buffer_bps"] == 5.0
        assert ctx.rejection_counts["ev_below_buffer"] == 1
        assert ctx.metrics["reject_count"] == 1
        assert ctx.settlement_calls
        assert ctx.adapter.submit_count == 0


class TestSlippageGate:
    def test_rejected_when_estimate_exceeds_max(self, default_config, redis_ops):
        # The processor estimates 0.0% slippage in paper mode; a negative ceiling is the
        # only public-path lever that trips slippage_reject(0.0, max_slip).
        ctx = _make_processor(redis_ops, default_config)
        _seed_ta(redis_ops, "m1", _make_signal())

        _run_market(ctx, "m1", max_slip=-0.01)

        event = ctx.decisions.last()
        assert event["reason"] == "slippage_reject"
        assert event["extra"]["estimated_slippage_pct"] == 0.0
        assert event["extra"]["max_slippage_pct"] == -0.01
        assert ctx.metrics["reject_count"] == 1
        assert ctx.settlement_calls
        assert ctx.adapter.submit_count == 0


class TestSizeResolution:
    def test_size_zero_rejected_when_no_capital_and_no_floor(self, default_config, redis_ops):
        default_config.executor.paper_dev_min_ticket_usd = 0.0  # disable PR-R floor
        ctx = _make_processor(redis_ops, default_config)
        _seed_ta(redis_ops, "m1", _make_signal())

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.0))

        event = ctx.decisions.last()
        assert event["reason"] == "size_zero"
        assert event["extra"]["max_size_pct"] == 0.0
        assert ctx.counters.skipped_size_zero == 1
        assert ctx.settlement_calls
        assert ctx.adapter.submit_count == 0

    def test_floor_applied_lets_zero_pct_trade_through(self, default_config, redis_ops):
        # max_size_pct 0 but approved + paper_mode + floor>0 → size resolves to the floor.
        default_config.executor.paper_dev_min_ticket_usd = 5.0
        ctx = _make_processor(redis_ops, default_config)
        _seed_ta(redis_ops, "m1", _make_signal())

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.0))

        assert ctx.decisions.last()["decision"] == "trade"
        position = ctx.position_tracker.load("m1")
        assert position is not None and position.size == 5.0


# ---------------------------------------------------------------------------
# Per-market liquidity guard (issue #18): block illiquid markets that inherited a
# global approval derived from a different, liquid market.
# ---------------------------------------------------------------------------

class TestLiquidityGate:
    @staticmethod
    def _seed_liquidity(redis_ops, market_id: str, available_liquidity_usd: float) -> None:
        snapshot = LiquiditySnapshot(
            mid_price=0.55,
            available_liquidity_usd=available_liquidity_usd,
            depth_bps=50.0,
            imbalance=0.55,
        )
        redis_ops.string_set(market_liquidity(market_id), json.dumps(snapshot.to_dict()))

    def test_below_floor_blocks_and_records_liquidity_skip(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config)
        _seed_ta(redis_ops, "m1", _make_signal())
        self._seed_liquidity(redis_ops, "m1", available_liquidity_usd=2_000.0)  # < $5k floor

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01))

        event = ctx.decisions.last()
        assert event["decision"] == "skip_market"
        assert event["reason"] == "liquidity"
        assert event["extra"]["available_liquidity_usd"] == 2_000.0
        assert ctx.adapter.submit_count == 0
        assert ctx.position_tracker.load("m1") is None
        assert redis_ops.exists(paper_position("m1")) is False
        assert redis_ops.hash_get(trade_pending("m1")) == {}
        assert ctx.settlement_calls  # latency written on the block path

    def test_above_floor_trades(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config)
        _seed_ta(redis_ops, "m1", _make_signal())
        self._seed_liquidity(redis_ops, "m1", available_liquidity_usd=50_000.0)  # >> $5k floor

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01))

        assert ctx.decisions.last()["decision"] == "trade"
        assert ctx.adapter.submit_count == 1
        assert ctx.position_tracker.load("m1") is not None

    def test_no_snapshot_is_lenient_and_trades(self, default_config, redis_ops):
        # No market:{id}:liquidity seeded — guard stays lenient (prod data pipeline seeds it).
        ctx = _make_processor(redis_ops, default_config)
        _seed_ta(redis_ops, "m1", _make_signal())

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01))

        assert ctx.decisions.last()["decision"] == "trade"
        assert ctx.adapter.submit_count == 1


# ---------------------------------------------------------------------------
# Per-setup weight selection (the fusion seam)
# ---------------------------------------------------------------------------

class TestPerSetupWeightSelection:
    def test_per_setup_weights_used_when_enabled(self, default_config, redis_ops):
        default_config.learning.per_setup_weights_enabled = True
        fuse = _RecordingFuse(FusedSignal(direction=None, confidence=0.0, probability=0.0))
        ctx = _make_processor(redis_ops, default_config, fuse_fn=fuse)
        _seed_ta(redis_ops, "m1", _make_signal(setup_id="wyckoff_spring"))
        redis_ops.hash_set(
            learner_weights_per_setup("wyckoff_spring"),
            LearnerWeights(ta=0.5, narrative=0.5, learner=0.0).to_redis_hash(),
        )

        _run_market(ctx, "m1", weights=_COLD_WEIGHTS)

        used = fuse.calls[0]["weights"]
        assert used.ta == 0.5 and used.narrative == 0.5  # per-setup, not the (1,0,0) fallback

    def test_falls_back_when_per_setup_weights_disabled(self, default_config, redis_ops):
        default_config.learning.per_setup_weights_enabled = False
        fuse = _RecordingFuse(FusedSignal(direction=None, confidence=0.0, probability=0.0))
        ctx = _make_processor(redis_ops, default_config, fuse_fn=fuse)
        _seed_ta(redis_ops, "m1", _make_signal(setup_id="wyckoff_spring"))
        redis_ops.hash_set(
            learner_weights_per_setup("wyckoff_spring"),
            LearnerWeights(ta=0.5, narrative=0.5, learner=0.0).to_redis_hash(),
        )

        _run_market(ctx, "m1", weights=_COLD_WEIGHTS)

        used = fuse.calls[0]["weights"]
        assert used.ta == 1.0 and used.narrative == 0.0  # fallback honoured

    def test_falls_back_when_per_setup_weights_absent(self, default_config, redis_ops):
        default_config.learning.per_setup_weights_enabled = True
        fuse = _RecordingFuse(FusedSignal(direction=None, confidence=0.0, probability=0.0))
        ctx = _make_processor(redis_ops, default_config, fuse_fn=fuse)
        _seed_ta(redis_ops, "m1", _make_signal(setup_id="wyckoff_spring"))  # no per-setup hash

        _run_market(ctx, "m1", weights=_COLD_WEIGHTS)

        used = fuse.calls[0]["weights"]
        assert used.ta == 1.0 and used.narrative == 0.0


# ---------------------------------------------------------------------------
# Happy path: a fully actionable signal opens a paper position
# ---------------------------------------------------------------------------

class TestSuccessfulPlacement:
    def test_opens_paper_position_and_marks_traded(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config, market_mid=0.55)
        _seed_ta(redis_ops, "m1", _make_signal(direction="YES", setup_id="wyckoff_spring"))

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01), now_ts=1_000.0)

        event = ctx.decisions.last()
        assert event["decision"] == "trade"
        assert event["reason"] == "order_placed"
        assert event["extra"]["direction"] == "YES"
        assert event["extra"]["size"] == 10.0  # 0.01 * 1000 paper capital
        assert event["extra"]["entry_odds"] == 0.55
        assert event["extra"]["setup_id"] == "wyckoff_spring"

        position = ctx.position_tracker.load("m1")
        assert position is not None
        assert position.direction == "YES"
        assert position.size == 10.0
        assert position.entry_odds == 0.55
        assert position.trade_id == "m1:1000000"

        pending = redis_ops.hash_get(trade_pending("m1"))
        assert pending["status"] == "open"
        assert pending["direction"] == "YES"

        assert ctx.counters.orders_opened_this_cycle == 1
        assert ctx.metrics["fill_count"] == 1
        assert ctx.settlement_calls
        assert ctx.adapter.submit_count == 1
        assert redis_ops.string_get(executor_last_trade("m1")) == "1"

    def test_entry_odds_falls_back_to_probability_without_mid(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config, market_mid=None)
        _seed_ta(redis_ops, "m1", _make_signal(probability=0.65))

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01))

        position = ctx.position_tracker.load("m1")
        assert position is not None and position.entry_odds == 0.65

    def test_no_paper_position_written_when_paper_mode_off(self, default_config, redis_ops):
        default_config.executor.paper_mode = False
        ctx = _make_processor(redis_ops, default_config)
        _seed_ta(redis_ops, "m1", _make_signal())

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01))

        # Trade bookkeeping (and its decision event) is paper-only; live mode records none.
        assert ctx.decisions.events == []
        assert ctx.position_tracker is None
        assert ctx.adapter.submit_count == 1  # order still submitted via the router
        assert redis_ops.string_get(executor_last_trade("m1")) == "1"  # still marked traded


# ---------------------------------------------------------------------------
# Mid-cycle data-staleness gate (issue #17): a flip observed after collect()
# halts the market and signals the agent to abort the remaining cycle.
# ---------------------------------------------------------------------------

class TestMidCycleStalenessGate:
    def test_process_market_halts_on_midcycle_stale(self, default_config, redis_ops):
        # data_fresh_check reports stale: the pipeline flipped system:data_stale mid-cycle.
        ctx = _make_processor(redis_ops, default_config, data_fresh_check=lambda: False)
        _seed_ta(redis_ops, "m1", _make_signal())  # fully actionable — would otherwise place

        halted = _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01))

        # process_market returns False so the agent halts the remaining per-market loop.
        assert halted is False
        # No order placed and no position bookkeeping written.
        assert ctx.adapter.submit_count == 0
        assert ctx.position_tracker.load("m1") is None
        assert redis_ops.exists(paper_position("m1")) is False
        assert redis_ops.hash_get(trade_pending("m1")) == {}
        assert ctx.metrics["fill_count"] == 0
        assert ctx.counters.orders_opened_this_cycle == 0
        # The processor records NO decision — the cycle-level skip is the agent's job.
        assert ctx.decisions.events == []

    def test_process_market_returns_true_on_normal_path(self, default_config, redis_ops):
        # Fresh data: the happy path trades and signals "continue" to the agent.
        ctx = _make_processor(redis_ops, default_config, data_fresh_check=lambda: True)
        _seed_ta(redis_ops, "m1", _make_signal(direction="YES"))

        proceeded = _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01))

        assert proceeded is True
        assert ctx.decisions.last()["decision"] == "trade"
        assert ctx.position_tracker.load("m1") is not None


# ---------------------------------------------------------------------------
# Order submission / retry (place_with_retry) and placement-failure handling
# ---------------------------------------------------------------------------

class TestPlaceWithRetry:
    def test_succeeds_on_first_attempt(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config, adapter=_adapter(default=_filled()))

        result = ctx.processor.place_with_retry("m1", "YES", 10.0, "MAKER_LIMIT")

        assert result.success is True
        assert result.order_id and result.order_id.startswith("poly-m1-")
        assert ctx.metrics["retry_count"] == 0
        assert ctx.adapter.submit_count == 1
        order = ctx.adapter.orders[0]
        assert (order.venue, order.symbol, order.direction, order.order_type) == (
            "polymarket",
            "m1",
            "YES",
            "MAKER_LIMIT",
        )

    def test_retries_then_succeeds(self, default_config, redis_ops):
        ctx = _make_processor(
            redis_ops, default_config, adapter=_adapter(results=[_rejected("thin_book")], default=_filled())
        )

        result = ctx.processor.place_with_retry("m1", "YES", 10.0, "MAKER_LIMIT")

        assert result.success is True
        assert ctx.metrics["retry_count"] == 1
        assert ctx.adapter.submit_count == 2

    def test_fails_after_max_retries(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config, adapter=_adapter(default=_rejected("book_empty")))

        result = ctx.processor.place_with_retry("m1", "YES", 10.0, "MAKER_LIMIT")

        assert result.success is False
        assert result.error_message == "book_empty"
        # retry_max=3 → 3 attempts; retry_count increments on attempts 1 and 2.
        assert ctx.metrics["retry_count"] == 2
        assert ctx.adapter.submit_count == 3


class TestPlacementFailureInPipeline:
    def test_alerts_records_skip_and_opens_nothing(self, default_config, redis_ops):
        ctx = _make_processor(redis_ops, default_config, adapter=_adapter(default=_rejected("book_empty")))
        _seed_ta(redis_ops, "m1", _make_signal())

        _run_market(ctx, "m1", risk_state=_approved(max_size_pct=0.01))

        assert ctx.alert_calls == [("m1", "book_empty")]
        event = ctx.decisions.last()
        assert event["reason"] == "place_failed"
        assert event["extra"]["error"] == "book_empty"
        assert ctx.settlement_calls  # latency written before the failure is handled
        assert ctx.position_tracker.load("m1") is None
        assert redis_ops.string_get(executor_last_trade("m1")) is None  # not marked traded


# ---------------------------------------------------------------------------
# Track boundary (HARD): the new Polymarket files never reach into HL space
# ---------------------------------------------------------------------------

def test_track_boundary_no_venues_or_domain_imports():
    root = Path(__file__).resolve().parents[2] / "src"
    forbidden = {"venues", "domain"}
    for rel in ("executor/market_processor.py", "executor/market_context_reader.py"):
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{rel} imports {node.module}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{rel} imports {alias.name}"
