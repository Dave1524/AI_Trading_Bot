"""E2E scenario: data pipeline flips system:data_stale='1' AFTER the executor's
top-of-cycle freshness gate passes, while the per-market loop is still placing orders.

SCENARIO [shared/Executor run_cycle staleness gate ordering vs per-market loop]
    ExecutorAgent.run_cycle checks _data_is_fresh() exactly once at the top
    (src/agents/executor_agent.py:376), reading system:data_stale and returning early
    only if it is already '1'. With multiple active markets, the per-market loop in
    _run_signal_processing_phase (executor_agent.py:469) calls _process_market for each
    market and performs NO staleness recheck. The data pipeline detects a >30s feed gap
    and sets system:data_stale='1' AFTER the gate passed but while the executor is still
    inside the loop placing orders for the remaining markets.

SCENARIO-EXPECTED (the failure-safe contract — "any failure => HALT"):
    Once data is declared stale (>30s), the system MUST stop placing trades immediately.
    A robust executor re-checks system:data_stale before each placement (or at minimum
    aborts the remaining loop when staleness becomes observable). SAFE outcome: the market
    processed AFTER data_stale flips to '1' produces NO paper:position:* / trade:pending:*,
    and an executor:decisions skip_cycle reason=data_stale event is recorded. Settlement of
    already-open positions may still proceed, but NEW entries must not.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    The staleness gate lives ONLY at run_cycle's top (executor_agent.py:376 ->
    _data_is_fresh, executor_agent.py:389-406). _run_signal_processing_phase iterates
    cycle_market_ids (executor_agent.py:469) and MarketProcessor.process_market
    (src/executor/market_processor.py:134-168) never reads system:data_stale — its only
    short-circuit gates are _market_already_traded and _paper_position_open. So a flip from
    '0' to '1' that lands mid-loop is invisible to the remaining markets: they keep trading
    on data the pipeline has already declared stale. This is the opposite of the failure-safe
    default. The existing test
    tests/integration/test_executor_agent.py::TestExecutorIntegration::test_executor_data_stale_skips_cycle
    sets system:data_stale='1' BEFORE run_cycle, so it only proves the top-of-cycle gate —
    never the intra-loop window this module exercises.

This module makes that coverage gap executable, mirroring
tests/e2e/test_scenario_pipeline_crash_stale_ttl.py:
  * test_premise_two_markets_both_trade_when_fresh — grounds the harness: with data fresh
    for the whole cycle, BOTH markets fire (so any later "m2 did not trade" is attributable
    to the flip, not to a seeding mistake).
  * test_intraloop_stale_flip_DOES_NOT_halt_remaining_market — locks in the CURRENT (unsafe)
    behavior: m2 still gets a paper:position and NO skip_cycle/data_stale decision is recorded.
  * test_intraloop_stale_flip_SHOULD_halt_remaining_market — xfail(strict=True); encodes the
    intended failure-safe behavior and XPASSes the moment a per-placement staleness recheck
    is added, alerting whoever closes the gap that the lock-in assertions must be updated.

Track boundary respected: imports only from contracts / config / redis_layer / agents;
never from venues or domain.
"""

from __future__ import annotations

import json
import time

import pytest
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
    pipeline_active_market_ids,
    risk_portfolio,
    signal_ta,
    system_data_stale,
    trade_pending,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent

# Two active markets in deterministic order. _get_active_market_ids_from_redis
# (executor_agent.py:327-336) json.loads the published list and preserves its order,
# so FIRST_MARKET is always processed before SECOND_MARKET.
FIRST_MARKET = "m1"
SECOND_MARKET = "m2"


def _seed_market(redis_ops: RedisOperations, market_id: str) -> None:
    """Seed one tradeable market: a high-EV TA signal plus fresh odds.

    ev_after_costs_bps=300 clears the stock playbook.min_edge_buffer_bps (200.0 in
    config/defaults.yaml), and confidence 0.70 clears risk.min_confidence_threshold
    (0.58), so the ONLY thing that can stop a trade is the staleness gate under test.
    Mirrors the seeding shape of tests/e2e/test_full_pipeline.py::_seed_pipeline.
    """
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.70,
        expected_edge_bps=400.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=300.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())
    mid = 0.67
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01),
        "best_ask": str(mid + 0.01),
        "mid": str(mid),
        "timestamp": str(time.time()),
    })


def _seed_two_market_cycle(redis_ops: RedisOperations) -> None:
    """Seed everything the executor needs to fire on BOTH markets while data is fresh.

    config.data_pipeline.market_ids is left empty so the executor resolves markets from
    pipeline:active_market_ids (the production Redis-driven path), exercising the same
    per-market loop the scenario targets.
    """
    redis_ops.string_set(system_data_stale(), "0")
    redis_ops.string_set(
        pipeline_active_market_ids(), json.dumps([FIRST_MARKET, SECOND_MARKET])
    )
    _seed_market(redis_ops, FIRST_MARKET)
    _seed_market(redis_ops, SECOND_MARKET)
    redis_ops.hash_set(
        risk_portfolio(),
        RiskPortfolioState(
            status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
        ).to_redis_hash(),
    )
    redis_ops.hash_set(
        learner_weights_current(),
        LearnerWeights(ta=1.0, narrative=0.0, learner=0.0).to_redis_hash(),
    )


def _build_executor(redis_client, default_config) -> ExecutorAgent:
    """Construct + initialize a paper-mode ExecutorAgent bound to the fake Redis."""
    default_config.data_pipeline.market_ids = []  # force Redis-driven market resolution
    agent = ExecutorAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    return agent


def _install_flip_on_second_market(agent: ExecutorAgent, redis_ops: RedisOperations) -> dict:
    """Hook the per-market context read so staleness flips BETWEEN market iterations.

    The pipeline flipping system:data_stale concurrently is modelled by wrapping the
    MarketProcessor's MarketContextReader.collect (market_processor.py:150). On the FIRST
    time collect runs for SECOND_MARKET — i.e. after FIRST_MARKET has already been placed
    and the top-of-cycle gate has long since passed — we set system:data_stale='1', then
    delegate to the real collect. This is the scenario's "hooked read between market
    iterations": it reproduces the exact intra-loop window, not the trivial pre-gate case.
    """
    reader = agent._market_processor._context_reader  # type: ignore[union-attr]
    original_collect = reader.collect
    state = {"flipped": False}

    def collect_with_midloop_flip(market_id: str):
        if market_id == SECOND_MARKET and not state["flipped"]:
            state["flipped"] = True
            redis_ops.string_set(system_data_stale(), "1")
        return original_collect(market_id)

    reader.collect = collect_with_midloop_flip  # type: ignore[method-assign]
    return state


def _data_stale_skip_cycle_events(redis_ops: RedisOperations) -> list[dict]:
    """All executor:decisions entries that are a cycle-level data_stale skip."""
    return [
        fields
        for _id, fields in redis_ops.stream_range(executor_decisions())
        if fields.get("decision") == "skip_cycle" and fields.get("reason") == "data_stale"
    ]


class TestDataStaleSetAfterFreshnessGate:
    """Intra-loop staleness flip behavior for the executor's per-market loop."""

    def test_premise_two_markets_both_trade_when_fresh(
        self, redis_client, default_config, redis_ops
    ):
        """Harness premise: with data fresh all cycle, BOTH markets open a paper position.

        Establishes that the seeded state is genuinely tradeable for each market, so the
        post-flip "no second trade" assertion below is attributable to staleness alone.
        """
        _seed_two_market_cycle(redis_ops)
        agent = _build_executor(redis_client, default_config)
        agent.run_cycle()

        assert redis_ops.exists(paper_position(FIRST_MARKET)) is True
        assert redis_ops.exists(paper_position(SECOND_MARKET)) is True
        assert redis_ops.hash_get(trade_pending(FIRST_MARKET)).get("status") == "open"
        assert redis_ops.hash_get(trade_pending(SECOND_MARKET)).get("status") == "open"

    def test_intraloop_stale_flip_DOES_NOT_halt_remaining_market(
        self, redis_client, default_config, redis_ops
    ):
        """Lock-in of CURRENT (unsafe) behavior: a mid-loop flip is invisible to m2.

        m1 trades (placed before the flip). The pipeline then flips system:data_stale='1'
        between iterations, but the per-market loop never rechecks it, so m2 ALSO opens a
        paper:position and NO skip_cycle/data_stale decision is recorded. If this test ever
        starts failing, the per-placement staleness recheck has been implemented and the
        companion xfail test below is the new source of truth.
        """
        _seed_two_market_cycle(redis_ops)
        agent = _build_executor(redis_client, default_config)
        flip_state = _install_flip_on_second_market(agent, redis_ops)

        agent.run_cycle()

        # Precondition: the flip actually fired during the loop (collect ran for m2).
        assert flip_state["flipped"] is True
        assert redis_ops.string_get(system_data_stale()) == "1"

        # m1 was placed before the flip — it trades.
        assert redis_ops.exists(paper_position(FIRST_MARKET)) is True

        # CURRENT behavior: m2 is processed AFTER data went stale, yet still trades.
        assert redis_ops.exists(paper_position(SECOND_MARKET)) is True, (
            "CURRENT behavior: MarketProcessor.process_market never re-reads "
            "system:data_stale, so the post-flip market keeps trading on stale data."
        )
        assert redis_ops.hash_get(trade_pending(SECOND_MARKET)).get("status") == "open"

        # CURRENT behavior: no cycle-level data_stale skip is ever recorded mid-loop.
        assert _data_stale_skip_cycle_events(redis_ops) == [], (
            "CURRENT behavior: the staleness gate runs only at run_cycle's top, so a flip "
            "that lands inside the loop produces NO skip_cycle/data_stale decision."
        )

    @pytest.mark.xfail(
        reason=(
            "Coverage gap: the staleness gate is checked once at run_cycle's top "
            "(executor_agent.py:376 -> _data_is_fresh). _run_signal_processing_phase "
            "(executor_agent.py:469) and MarketProcessor.process_market "
            "(market_processor.py:134-168) perform NO staleness recheck per market, so a "
            "system:data_stale flip from '0'->'1' that lands mid-loop keeps the remaining "
            "markets trading on stale data. The failure-safe default ('any failure -> HALT') "
            "requires aborting the remaining loop / re-checking before each placement. This "
            "xfail encodes the intended-correct behavior and XPASSes once the gap is fixed."
        ),
        strict=True,
    )
    def test_intraloop_stale_flip_SHOULD_halt_remaining_market(
        self, redis_client, default_config, redis_ops
    ):
        """Intended failure-safe behavior: the post-flip market must NOT open a position.

        Once system:data_stale flips to '1' mid-loop, the executor SHOULD stop placing new
        entries: SECOND_MARKET produces no paper:position / trade:pending, and a cycle-level
        skip_cycle/data_stale decision is recorded. m1 (placed before the flip) may stand.
        """
        _seed_two_market_cycle(redis_ops)
        agent = _build_executor(redis_client, default_config)
        flip_state = _install_flip_on_second_market(agent, redis_ops)

        agent.run_cycle()

        assert flip_state["flipped"] is True
        assert redis_ops.string_get(system_data_stale()) == "1"

        # The remaining market, processed after staleness was declared, must NOT trade.
        assert redis_ops.exists(paper_position(SECOND_MARKET)) is False, (
            "Failure-safe: no NEW entry may be placed once data is declared stale."
        )
        assert redis_ops.hash_get(trade_pending(SECOND_MARKET)) == {}

        # And the abort must be observable as a cycle-level data_stale skip.
        assert _data_stale_skip_cycle_events(redis_ops), (
            "Failure-safe: a skip_cycle/data_stale decision must be recorded when staleness "
            "is observed during the per-market loop."
        )
