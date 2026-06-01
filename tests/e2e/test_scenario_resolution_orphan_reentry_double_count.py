"""E2E scenario: resolved market re-published with same id -> orphaned re-entry -> learner double-count.

SCENARIO [polymarket/Executor MarketProcessor entry guard vs settle phase — open-position seam]
    Cycle N: paper:position:{id} is opened and executor:last_trade:{id} is set with
    TTL=cycle_interval_sec (market_processor.py:517-522 _mark_market_traded). The market
    then resolves and the pipeline briefly drops the id from pipeline:active_market_ids;
    the old position is NOT settled (orphaned), so no trade:log:{id:t1} exists yet. The
    pipeline then RE-PUBLISHES the SAME id as a fresh round and writes a new actionable
    signal:ta:{id}. By the re-entry cycle executor:last_trade:{id} has expired and the
    orphaned paper:position:{id} has been independently cleared/expired, so
    PaperPositionTracker.has_open(id) returns False.

SCENARIO-EXPECTED (the failure-safe contract this seam is meant to enforce):
    Opening a NEW entry MUST first verify the market has not already resolved by reading
    market:{id}:resolution. If a resolution is present for the current round the executor
    must ABSTAIN — record an executor:decisions skip_market with reason='already_resolved'
    and write NO new paper:position:{id}. At most one trade:log per (market_id, resolution
    round) may ever reach the learner feed (risk/trade_log_reader.get_trade_logs_since).

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    MarketProcessor.process_market (market_processor.py:134-168) runs exactly two entry
    gates before opening a position:
      1. _market_already_traded (market_processor.py:170-183) — only reads
         executor:last_trade:{id} (TTL key). Once that TTL expires the gate passes.
      2. _paper_position_open (market_processor.py:185-192) — only checks
         position_tracker.has_open(id). Once the orphan is gone the gate passes.
    There is NO read of market:{id}:resolution anywhere in the entry path. A repo-wide grep
    confirms market_resolution() is referenced ONLY by its own definition and KEY_REGISTRY
    in redis_layer/keys.py (keys.py:90,235) — no production code consumes it. So with the
    orphan cleared and the TTL expired, a fresh signal re-opens a SECOND paper:position:{id}
    with a NEW trade_id (market_id:now_ms, market_processor.py:425) even though
    market:{id}:resolution is set.
    The double-count leg is likewise unguarded: get_trade_logs_since
    (risk/trade_log_reader.py:14-40) does a blind trade:log:* scan with no dedup by
    (market_id, resolution round), so if the orphan is later force-settled it yields
    trade:log:{id:t1} while the re-entry yields trade:log:{id:t2} and BOTH are fed to the
    learner for one underlying resolution — inflating the 50-trade window and
    double-weighting that setup's outcome.

This module makes the coverage gap executable, mirroring
tests/e2e/test_scenario_pipeline_crash_stale_ttl.py:
  * test_reentry_books_second_position_when_market_already_resolved — drives the REAL
    ExecutorAgent through the full sequence and locks in the CURRENT (unsafe) behavior:
    a second paper:position:{id} opens despite market:{id}:resolution being set, and no
    skip_market/already_resolved decision is recorded. Green today; documents the gap.
  * test_double_count_both_orphan_and_reentry_logs_reach_learner_feed — locks in the
    learner-feed leg: two trade:log entries for one resolution both pass
    get_trade_logs_since. Green today.
  * test_reentry_SHOULD_abstain_when_market_already_resolved — xfail(strict=True); encodes
    the intended-correct failure-safe behavior. It flips to a hard failure the moment the
    resolution guard lands, alerting whoever closes the gap that the lock-in assertions
    above must be updated.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor — never from venues or domain.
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
    TradeLog,
    TradeOutcome,
)
from redis_layer.keys import (
    executor_decisions,
    executor_last_trade,
    learner_weights_current,
    market_odds,
    market_resolution,
    paper_position,
    pipeline_active_market_ids,
    risk_portfolio,
    signal_ta,
    system_data_stale,
    trade_log,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent
from risk.trade_log_reader import get_trade_logs_since

MARKET_ID = "mkt_resolve_1"


def _seed_actionable_signal(redis_ops: RedisOperations, market_id: str = MARKET_ID) -> None:
    """Write a fresh, high-EV actionable TA signal for `market_id` (re-published round).

    EV is set comfortably above the test's lowered min_edge_buffer_bps so the consumption
    rule passes and the only thing that could stop a second entry is a resolution guard.
    Mirrors the seeding shape in tests/unit/test_min_ticket_floor.py::_write_signal, which
    is the proven pattern for getting the real ExecutorAgent to open a paper position.
    """
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.55,
        confidence=0.70,
        expected_edge_bps=300.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=250.0,
        expected_fill_prob=0.90,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())


def _seed_tradeable_state(redis_ops: RedisOperations, market_id: str = MARKET_ID) -> None:
    """Seed everything the Executor needs to fire an entry for `market_id`.

    Fresh staleness gate, pipeline-published active list (config market_ids left empty so
    the agent resolves markets from Redis), approved risk portfolio, cold-start learner
    weights, fresh odds, and an actionable TA signal.
    """
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([market_id]))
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
    mid = 0.51
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01),
        "best_ask": str(mid + 0.01),
        "mid": str(mid),
        "timestamp": str(time.time()),
    })
    _seed_actionable_signal(redis_ops, market_id)


def _make_executor(redis_client, default_config, redis_ops: RedisOperations) -> ExecutorAgent:
    """Construct a paper-mode ExecutorAgent bound to the seeded RedisOperations.

    Lowers min_edge_buffer_bps to 0.0 (the working pattern from test_min_ticket_floor.py)
    so the consumption rule is not the gate under test, and forces Redis-driven market
    resolution by clearing config market_ids. Binds .redis_ops to the seeded ops exactly
    like tests/e2e/test_scenario_pipeline_crash_stale_ttl.py does.
    """
    default_config.executor.paper_mode = True
    default_config.data_pipeline.market_ids = []
    default_config.playbook.min_edge_buffer_bps = 0.0

    redis_ops.string_set(system_data_stale(), "0")
    agent = ExecutorAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.redis_ops = redis_ops
    return agent


def _drive_initial_entry(agent: ExecutorAgent, redis_ops: RedisOperations) -> None:
    """Cycle N: open the first paper:position:{id} and set executor:last_trade:{id}."""
    agent.run_cycle()
    assert redis_ops.exists(paper_position(MARKET_ID)) is True, (
        "precondition: cycle N must open the first paper position"
    )
    assert redis_ops.string_get(executor_last_trade(MARKET_ID)) == "1", (
        "precondition: cycle N must set the executor:last_trade TTL guard"
    )
    # Unsettled: no trade:log yet (the position is orphaned before settlement).
    assert redis_ops.keys_scan("trade:log:*", count=50) == []


def _orphan_resolve_and_republish(redis_ops: RedisOperations) -> None:
    """Reproduce the seam between cycles:

    1. Market resolves -> market:{id}:resolution is written.
    2. Orphaned paper:position:{id} is independently cleared/expired (deletion is the
       deterministic stand-in; fakeredis has no wall-clock TTL eviction).
    3. executor:last_trade:{id} TTL has elapsed (delete = post-expiry observable state).
    4. The SAME id is re-published with a fresh actionable signal (new round).
    """
    redis_ops.hash_set(market_resolution(MARKET_ID), {
        "result": "YES",
        "resolved_at": str(time.time()),
    })
    redis_ops.delete(paper_position(MARKET_ID))
    redis_ops.delete(executor_last_trade(MARKET_ID))
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([MARKET_ID]))
    _seed_actionable_signal(redis_ops)

    # Confirm the exact trigger preconditions before the re-entry cycle.
    assert redis_ops.exists(paper_position(MARKET_ID)) is False, "orphan must be gone"
    assert redis_ops.string_get(executor_last_trade(MARKET_ID)) is None, "TTL must be expired"
    assert redis_ops.exists(market_resolution(MARKET_ID)) is True, "resolution must be set"


def _skip_market_already_resolved(redis_ops: RedisOperations) -> list:
    """Return executor:decisions entries that skip THIS market with reason=already_resolved."""
    decisions = redis_ops.stream_range(executor_decisions())
    return [
        fields
        for _id, fields in decisions
        if fields.get("decision") == "skip_market"
        and fields.get("reason") == "already_resolved"
        and fields.get("market_id") == MARKET_ID
    ]


class TestResolutionOrphanReentryDoubleCount:
    """Resolved-market re-entry seam: entry guard never reads market:{id}:resolution."""

    def test_reentry_books_second_position_when_market_already_resolved(
        self, redis_client, default_config, redis_ops
    ):
        """Lock-in of CURRENT (unsafe) behavior: a resolved market re-opens a 2nd position.

        This is the documented coverage gap. If this test ever starts failing, the
        resolution entry-guard has been implemented and the companion xfail test below
        should become the new source of truth.
        """
        _seed_tradeable_state(redis_ops)
        agent = _make_executor(redis_client, default_config, redis_ops)

        # --- Cycle N: open the first (soon-to-be-orphaned) position ---
        _drive_initial_entry(agent, redis_ops)

        # --- Seam: resolve, orphan, expire TTL, re-publish same id ---
        _orphan_resolve_and_republish(redis_ops)

        # --- Cycle N+1: re-entry attempt against the already-resolved market ---
        agent.run_cycle()

        # CURRENT behavior: a brand-new paper:position:{id} is booked despite resolution.
        assert redis_ops.exists(paper_position(MARKET_ID)) is True, (
            "CURRENT behavior: entry guard checks only executor:last_trade TTL and "
            "has_open(); with both clear it opens a SECOND position even though "
            "market:{id}:resolution is set."
        )
        # And no already_resolved abstain was recorded (the guard does not exist).
        assert _skip_market_already_resolved(redis_ops) == [], (
            "CURRENT behavior: no skip_market/already_resolved decision is written because "
            "market:{id}:resolution is never read in the entry path."
        )

    def test_double_count_both_orphan_and_reentry_logs_reach_learner_feed(self, redis_ops):
        """Lock-in: two trade:log entries for ONE resolution both pass the learner feed.

        Reproduces the downstream hazard: if the orphan is later force-settled it yields
        trade:log:{id:t1} while the re-entry yields trade:log:{id:t2}. get_trade_logs_since
        (risk/trade_log_reader.py) does a blind trade:log:* scan with no dedup by
        (market_id, resolution round), so BOTH feed the learner for one underlying event.
        """
        now = time.time()
        for suffix, ts in (("t1", now - 10), ("t2", now - 5)):
            trade_id = f"{MARKET_ID}:{suffix}"
            log = TradeLog(
                market_id=MARKET_ID,
                direction="YES",
                size=10.0,
                outcome=TradeOutcome.WIN,
                pnl_pct=0.02,
                timestamp_placed=ts,
                expected_cost_bps=50.0,
                realized_cost_bps=50.0,
                order_intent=OrderIntent.MAKER_LIMIT,
                filled=True,
                timestamp_fill=ts,
                setup_id="wyckoff_spring",
            )
            redis_ops.hash_set(trade_log(trade_id), log.to_redis_hash())

        logs = get_trade_logs_since(redis_ops, since_ts=now - 3600, max_keys=100)

        # CURRENT behavior: BOTH logs reach the learner for a single resolution event.
        same_market_logs = [log for log in logs if log.market_id == MARKET_ID]
        assert len(same_market_logs) == 2, (
            "CURRENT behavior: get_trade_logs_since has no (market_id, resolution round) "
            "dedup, so both the orphan-settle and re-entry logs are fed to the learner — "
            "double-counting one underlying resolution."
        )
        assert {log.setup_id for log in same_market_logs} == {"wyckoff_spring"}

    @pytest.mark.xfail(
        reason=(
            "Coverage gap: MarketProcessor.process_market (market_processor.py:134-168) "
            "gates entries only on executor:last_trade TTL (_market_already_traded, "
            "market_processor.py:170-183) and has_open() (_paper_position_open, "
            "market_processor.py:185-192). It never reads market:{id}:resolution "
            "(market_resolution() is referenced only by its own definition + KEY_REGISTRY "
            "in keys.py:90,235). So once an orphan is cleared and the TTL expires, a fresh "
            "signal re-opens a SECOND position on an already-resolved market, and a later "
            "force-settle double-counts that setup into the learner feed. The failure-safe "
            "default requires reading market:{id}:resolution before opening an entry and "
            "abstaining (skip_market reason=already_resolved) when a resolution is present. "
            "This xfail encodes the intended-correct behavior and XPASSes once fixed."
        ),
        strict=True,
    )
    def test_reentry_SHOULD_abstain_when_market_already_resolved(
        self, redis_client, default_config, redis_ops
    ):
        """Intended failure-safe: a re-entry on a resolved market must abstain, not book."""
        _seed_tradeable_state(redis_ops)
        agent = _make_executor(redis_client, default_config, redis_ops)

        _drive_initial_entry(agent, redis_ops)
        _orphan_resolve_and_republish(redis_ops)

        agent.run_cycle()

        # SHOULD: no new position is opened on the already-resolved market.
        assert redis_ops.exists(paper_position(MARKET_ID)) is False, (
            "Re-entry must NOT open a new paper:position when market:{id}:resolution is set"
        )
        # SHOULD: an explicit already_resolved abstain is recorded for the dashboard/CLI.
        assert _skip_market_already_resolved(redis_ops), (
            "Executor should record skip_market reason=already_resolved when the market "
            "has already resolved for the current round"
        )
