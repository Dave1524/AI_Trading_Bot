"""E2E scenario: CLOB partial fill recorded as the FULL intended size (position-integrity breach).

SCENARIO [polymarket/executor fill accounting]
    The Executor resolves a $30 YES order (max_size_pct=0.03 * paper_capital_usd=1000)
    and calls place_with_retry. The venue fills only $12 of the $30 (thin book) and the
    remaining $18 rejects on slippage, so the venue returns a PARTIAL fill:
    OrderResult(filled=True, fill_price=0.55, size=12.0) where size (12.0) < the requested
    order.size (30.0). MockClobAdapter has no partial-fill mode, so the partial is injected
    by registering an ExecutionAdapter on the agent's VenueExecutionRouter that returns an
    OrderResult whose .size differs from the requested order.size.

SCENARIO-EXPECTED (the safety contract):
    The open paper:position:{market_id}.size, trade:pending:{market_id}.size, the
    executor:decisions 'trade' event extra.size, and (at settlement) trade:log:{trade_id}.size
    MUST ALL equal the ACTUAL filled 12.0 — never the intended 30.0. Settlement PnL
    (pnl_usdc = net_pnl * position.size) must be computed on 12.0. Over-stating size by 2.5x
    is a silent position-integrity breach.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    place_with_retry (src/executor/market_processor.py:547-550) calls
    ore = self._venue_router.submit(order), which yields an OrderResult carrying .size
    (src/adapters/types.py:52), then returns PlaceResult(success=True, order_id=oid) and
    DISCARDS ore.size. PlaceResult (src/executor/clob_adapter.py:11-17) has NO filled_size
    field. _open_paper_position (market_processor.py:414-459) therefore uses the REQUESTED
    `size` argument for PaperPosition.size (line 480 via _build_paper_position), the
    trade:pending hash (line 504), and the executor:decisions 'trade' extra["size"]
    (line 454). At settlement, _build_log (src/executor/paper_settlement.py:149) and
    pnl_usdc (line 244) both read position.size. So every observable size reflects the
    intended 30.0, never the filled 12.0 — the bug the catalog flags. No production code is
    modified here; the fix surface is PlaceResult carrying filled_size and the position/log
    propagating OrderResult.size.

This module makes that coverage gap executable, mirroring
tests/e2e/test_scenario_pipeline_crash_stale_ttl.py:
  * test_partial_fill_recorded_as_intended_size_CURRENT — GREEN lock-in of the unsafe
    behavior: every size surface equals the intended 30.0 even though only 12.0 filled.
  * test_partial_fill_SHOULD_record_actual_filled_size — xfail(strict=True): encodes the
    intended-correct behavior (every size surface equals the filled 12.0). It flips to a
    hard failure the moment PlaceResult.filled_size is wired through, alerting whoever closes
    the gap that the lock-in assertions above must be updated.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor and the neutral adapters package (adapters.types / adapters.interfaces) — never
from venues or domain.
"""

from __future__ import annotations

import time

import pytest

from adapters.interfaces import ExecutionAdapter
from adapters.types import OrderResult, UnifiedOrder, UnifiedPosition
from contracts import (
    InvalidationRules,
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
)
from redis_layer.keys import (
    executor_decisions,
    learner_weights_current,
    market_odds,
    paper_position,
    risk_portfolio,
    signal_ta,
    system_data_stale,
    trade_log,
    trade_pending,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent

MARKET_ID = "m1"
# max_size_pct (0.03) * paper_capital_usd (1000.0) -> resolved/requested order size.
MAX_SIZE_PCT = 0.03
INTENDED_SIZE = 30.0  # what the executor resolves and sends to the venue
FILLED_SIZE = 12.0    # what the venue actually fills (thin book; remainder rejects)


class _PartialFillAdapter:
    """ExecutionAdapter that fills less than requested — the scenario's thin-book venue.

    Returns OrderResult(filled=True, fill_price=0.55, size=FILLED_SIZE) whenever the
    requested order.size exceeds FILLED_SIZE, exactly reproducing the catalog trigger:
    an OrderResult whose .size (12.0) is strictly less than order.size (30.0). The
    requested size of the last submitted order is recorded so the test can prove
    requested != filled at the seam where the bug occurs.
    """

    def __init__(self, fill_size: float) -> None:
        self._fill_size = fill_size
        self.last_requested_size: float | None = None

    def submit_order(self, order: UnifiedOrder) -> OrderResult:
        self.last_requested_size = order.size
        filled = min(order.size, self._fill_size)
        return OrderResult(filled=True, fill_price=0.55, size=filled, reject_reason=None)

    def cancel_order(self, order_id: str) -> bool:  # pragma: no cover - protocol completeness
        return True

    def get_positions(self) -> list[UnifiedPosition]:  # pragma: no cover - protocol completeness
        return []


def _seed_tradeable_state(redis_ops: RedisOperations, market_id: str = MARKET_ID) -> None:
    """Seed everything the Executor needs to fire one $30 YES trade.

    Mirrors tests/e2e/test_full_pipeline.py::_seed_pipeline: fresh data flag, a high-EV TA
    signal (ev_after_costs_bps well above playbook.min_edge_buffer_bps=200 so consumption
    passes), an approved risk portfolio with max_size_pct=0.03 (-> $30 resolved size),
    cold-start learner weights (ta=1.0), and fresh odds at mid 0.67.
    """
    redis_ops.string_set(system_data_stale(), "0")

    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.70,  # > min_confidence_threshold (0.58) after fusion (ta weight 1.0)
        expected_edge_bps=400.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=300.0,  # > playbook.min_edge_buffer_bps (200) -> consumption passes
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),  # time_in_trade_exit_sec=0 -> settles next cycle
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())

    # max_size_pct=0.03 -> resolve_size = 0.03 * 1000.0 = $30 requested order size.
    risk_state = RiskPortfolioState(
        status="approved", max_size_pct=MAX_SIZE_PCT, reason="ok", timestamp=time.time()
    )
    redis_ops.hash_set(risk_portfolio(), risk_state.to_redis_hash())

    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())

    mid = 0.67
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01),
        "best_ask": str(mid + 0.01),
        "mid": str(mid),
        "timestamp": str(time.time()),
    })


def _build_agent_with_partial_fill(
    redis_client, default_config, adapter: _PartialFillAdapter
) -> ExecutorAgent:
    """Construct the real ExecutorAgent and route Polymarket orders through `adapter`.

    Follows the exemplar's construction (config + redis_client, then _initialize()).
    _initialize() builds the VenueExecutionRouter and registers a PolymarketExecutionAdapter;
    we overwrite that registration with the partial-fill adapter so the venue returns an
    OrderResult whose .size (12.0) is less than the resolved order.size (30.0) — the only
    deviation from a normal full-fill run.
    """
    default_config.data_pipeline.market_ids = [MARKET_ID]
    agent = ExecutorAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    assert agent._venue_router is not None
    agent._venue_router.register("polymarket", adapter)
    return agent


def _trade_decision_size(redis_ops: RedisOperations) -> str:
    """Return the executor:decisions 'trade' event's serialized extra.size (single trade)."""
    decisions = redis_ops.stream_range(executor_decisions())
    trades = [
        fields for _id, fields in decisions if fields.get("decision") == "trade"
    ]
    assert len(trades) == 1, f"expected exactly one 'trade' decision, got {len(trades)}"
    return trades[0]["size"]


class TestPartialFillSizeRecording:
    """A $12 partial fill on a $30 order: where does the recorded size land?"""

    def test_partial_fill_recorded_as_intended_size_CURRENT(
        self, redis_client, default_config, redis_ops
    ):
        """Lock-in of CURRENT (unsafe) behavior: every size surface equals the intended 30.0.

        This is the documented coverage gap. place_with_retry discards OrderResult.size and
        _open_paper_position uses the requested size argument, so the partial fill is invisible.
        If this test ever starts failing, the filled_size has been propagated and the companion
        xfail test below becomes the source of truth.
        """
        adapter = _PartialFillAdapter(fill_size=FILLED_SIZE)
        _seed_tradeable_state(redis_ops)
        agent = _build_agent_with_partial_fill(redis_client, default_config, adapter)

        # --- ENTRY cycle: resolves $30, submits, opens a paper position from the partial fill ---
        agent.run_cycle()

        # The venue genuinely received a $30 request but only filled $12 — the seam of the bug.
        assert adapter.last_requested_size == INTENDED_SIZE
        assert adapter.last_requested_size != FILLED_SIZE

        # paper:position:{id}.size — CURRENT: the intended 30.0, NOT the filled 12.0.
        position = redis_ops.hash_get(paper_position(MARKET_ID))
        assert position != {}, "entry cycle must open a paper position"
        assert float(position["size"]) == INTENDED_SIZE
        trade_id = position["trade_id"]

        # trade:pending:{id}.size — CURRENT: the intended 30.0.
        pending = redis_ops.hash_get(trade_pending(MARKET_ID))
        assert pending != {}
        assert float(pending["size"]) == INTENDED_SIZE

        # executor:decisions 'trade' extra.size — CURRENT: the intended 30.0.
        assert float(_trade_decision_size(redis_ops)) == INTENDED_SIZE

        # --- SETTLEMENT cycle: position settles (time_in_trade_exit_sec=0; entry==mid -> close) ---
        agent.run_cycle()

        log_keys = redis_ops.keys_scan("trade:log:*", count=20)
        assert len(log_keys) == 1, "settlement must write exactly one trade:log"
        assert log_keys[0] == trade_log(trade_id)
        log = redis_ops.hash_get(log_keys[0])
        assert log["market_id"] == MARKET_ID
        assert log["filled"] == "1"
        # trade:log:{id}.size — CURRENT: the intended 30.0, NOT the filled 12.0.
        assert float(log["size"]) == INTENDED_SIZE

        # Position cleared after settlement (no double-settle concern here).
        assert redis_ops.exists(paper_position(MARKET_ID)) is False

    @pytest.mark.xfail(
        reason=(
            "Position-integrity gap: place_with_retry (src/executor/market_processor.py:"
            "547-550) returns PlaceResult(success=True) and discards OrderResult.size; "
            "PlaceResult (src/executor/clob_adapter.py:11-17) carries no filled_size, and "
            "_open_paper_position (market_processor.py:414-459) uses the requested size for "
            "PaperPosition.size, trade:pending.size, and the executor:decisions 'trade' "
            "extra.size. At settlement _build_log (src/executor/paper_settlement.py:149) and "
            "pnl_usdc (line 244) read position.size. A $12 fill on a $30 order is therefore "
            "recorded as $30 — a 2.5x exposure over-statement. SAFE behavior requires "
            "propagating OrderResult.size into PlaceResult and the position/log. This xfail "
            "encodes the intended-correct behavior and will XPASS once the gap is fixed."
        ),
        strict=True,
    )
    def test_partial_fill_SHOULD_record_actual_filled_size(
        self, redis_client, default_config, redis_ops
    ):
        """Intended SAFE behavior: every size surface equals the actually filled 12.0."""
        adapter = _PartialFillAdapter(fill_size=FILLED_SIZE)
        _seed_tradeable_state(redis_ops)
        agent = _build_agent_with_partial_fill(redis_client, default_config, adapter)

        # --- ENTRY cycle ---
        agent.run_cycle()

        position = redis_ops.hash_get(paper_position(MARKET_ID))
        assert position != {}, "entry cycle must open a paper position"
        trade_id = position["trade_id"]
        # SHOULD: the open position reflects the actual fill, not the requested size.
        assert float(position["size"]) == FILLED_SIZE

        pending = redis_ops.hash_get(trade_pending(MARKET_ID))
        assert pending != {}
        assert float(pending["size"]) == FILLED_SIZE

        assert float(_trade_decision_size(redis_ops)) == FILLED_SIZE

        # --- SETTLEMENT cycle ---
        agent.run_cycle()

        log_keys = redis_ops.keys_scan("trade:log:*", count=20)
        assert len(log_keys) == 1
        assert log_keys[0] == trade_log(trade_id)
        log = redis_ops.hash_get(log_keys[0])
        # SHOULD: the settled trade log records the actual filled size.
        assert float(log["size"]) == FILLED_SIZE
