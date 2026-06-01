"""E2E scenario: Resolved market dropped from active_market_ids orphans an open position.

SCENARIO [polymarket/Executor settle phase — PaperSettlementService.settle_cycle]
    An open paper:position:{old_id} exists and is past its time_horizon_sec (ready to
    close). The pipeline lifecycle has already moved past resolution: it rewrote
    pipeline:active_market_ids to '["new_id"]' (old_id removed because it resolved) and
    set market:{old_id}:resolution='NO'. The Executor has an empty config market_ids, so
    its settle phase resolves the iteration set from Redis via
    _get_active_market_ids_from_redis() == ['new_id'] only — old_id is never visited.

SCENARIO-EXPECTED (the failure-safe contract):
    A position that is ready to settle MUST be settled (or resolution-settled) even after
    its market leaves pipeline:active_market_ids. Settlement should scan ALL open
    paper:position:* keys (or merge resolved-but-removed ids), settle old_id, write
    EXACTLY ONE trade:log:{old_id}, increment ta:calibration:{old_id}, and clear
    paper:position:{old_id}. A position must NEVER be lost to TTL with zero trade log —
    that is an unrecorded position that corrupts win-rate / PnL accounting. No NEW trade
    may be placed on old_id (it has resolved).

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    PaperSettlementService.settle_cycle (src/executor/paper_settlement.py:55-61) iterates
    ONLY the supplied active_market_ids list. ExecutorAgent._settle_open_positions
    (src/agents/executor_agent.py:584-589) passes
    `self._market_ids or self._get_active_market_ids_from_redis()`, and
    _get_active_market_ids_from_redis (executor_agent.py:327-336) reads
    pipeline:active_market_ids. With config market_ids empty, the iteration set is
    ['new_id']; old_id is never visited, so no trade:log:{old_id} is written,
    ta:calibration:{old_id} is never incremented, and paper:position:{old_id} silently
    expires at TTL (time_horizon_sec * 2; PaperPositionTracker.store —
    src/executor/paper_position_tracker.py:172). The TTL-loss / silent-expiry hazard is
    NOT covered: the canary test_no_orphaned_positions_after_settlement uses the same
    market ids throughout and never removes a market mid-flight.

This module makes that coverage gap executable (mirrors the
test_scenario_pipeline_crash_stale_ttl.py latent-bug pattern):
  * test_orphan_position_is_NOT_settled_when_removed_from_active_ids — locks in the
    CURRENT (unsafe) behavior so the suite is green today and the gap is documented.
  * test_orphan_position_SHOULD_be_settled_even_when_removed_from_active_ids — xfail
    (strict); encodes the intended failure-safe behavior and XPASSes the moment the gap
    is fixed, alerting whoever closes it to update the lock-in assertions above.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor; never venues or domain.
"""

from __future__ import annotations

import json
import time

import pytest

from contracts import LearnerWeights, RiskPortfolioState
from executor.paper_position_tracker import PaperPosition, PaperPositionTracker
from redis_layer.keys import (
    learner_weights_current,
    market_odds,
    market_resolution,
    paper_position,
    pipeline_active_market_ids,
    risk_portfolio,
    ta_calibration,
    trade_log,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent

OLD_ID = "old_resolved_market"
NEW_ID = "new_active_market"
TIME_HORIZON_SEC = 300
# Position age must sit ABOVE time_horizon_sec (so it is ready to settle if visited) but
# BELOW the executor's stale_position_max_age_sec=600 startup-cleanup threshold
# (config/defaults.yaml:148). Otherwise _initialize()'s clear_stale_positions
# (executor_agent.py:204) would delete it before the settle phase runs, masking the
# active-ids orphaning this scenario is about. 450 sits squarely in (300, 600).
POSITION_AGE_SEC = 450.0
CALIBRATION_BUCKET = 3


def _make_orphan_position(market_id: str = OLD_ID) -> PaperPosition:
    """Open, horizon-elapsed YES position. WIN-bound (entry 0.50, settles at mid 0.60)."""
    return PaperPosition(
        trade_id=f"{market_id}:1000",
        market_id=market_id,
        direction="YES",
        size=10.0,
        entry_odds=0.50,
        entry_time=time.time() - POSITION_AGE_SEC,
        time_horizon_sec=TIME_HORIZON_SEC,
        time_in_trade_exit_sec=120,
        price_below=None,
        price_above=None,
        expected_cost_bps=0.0,
        setup_id="wyckoff_spring",
        order_intent="MAKER_LIMIT",
        gas_usd=0.0,
        calibration_bucket=CALIBRATION_BUCKET,
    )


def _seed_orphan_scenario(redis_ops: RedisOperations) -> None:
    """Reproduce the scenario end-state on Redis.

    Mirrors the seed-then-drive pattern of tests/e2e/test_full_pipeline.py::_seed_pipeline
    and test_scenario_paper_settle_no_double_settle.py::_make_position, but the variable
    under test is that OLD_ID has been removed from pipeline:active_market_ids while its
    paper:position:{OLD_ID} remains open and horizon-elapsed.
    """
    # 1. Open, horizon-elapsed position on the now-resolved market. store() also sets the
    #    TTL = time_horizon_sec * 2 — the exact TTL the scenario says it silently expires at.
    PaperPositionTracker(redis_ops).store(_make_orphan_position(OLD_ID))

    # 2. The pipeline has resolved OLD_ID and dropped it: active list now holds NEW_ID only.
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([NEW_ID]))

    # 3. The resolution result is published for OLD_ID (NO).
    redis_ops.string_set(market_resolution(OLD_ID), "NO")

    # 4. Odds for OLD_ID still readable (mid 0.60 -> WIN for a YES @ 0.50 entry) so the
    #    settlement service, IF it ever visited OLD_ID, would close it rather than skip on
    #    missing odds (paper_settlement.py:67-74).
    redis_ops.hash_set(market_odds(OLD_ID), {
        "best_bid": "0.59", "best_ask": "0.61", "mid": "0.60",
        "timestamp": str(time.time()),
    })

    # 5. Odds for the new active market (so an entry leg has data; not central to the test).
    redis_ops.hash_set(market_odds(NEW_ID), {
        "best_bid": "0.49", "best_ask": "0.51", "mid": "0.50",
        "timestamp": str(time.time()),
    })

    # 6. Gates the real run_cycle() must pass to reach the settle phase: fresh data and an
    #    approved global risk verdict, plus cold-start learner weights.
    from redis_layer.keys import system_data_stale

    redis_ops.string_set(system_data_stale(), "0")
    approved = RiskPortfolioState(
        status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
    )
    redis_ops.hash_set(risk_portfolio(), approved.to_redis_hash())
    redis_ops.hash_set(
        learner_weights_current(), LearnerWeights(ta=1.0, narrative=0.0, learner=0.0).to_redis_hash()
    )


def _drive_executor_settle(redis_client, default_config, redis_ops) -> ExecutorAgent:
    """Construct + drive the REAL ExecutorAgent through run_cycle().

    Settlement runs FIRST inside _run_polymarket_cycle (executor_agent.py:408-410) in
    paper mode, so a single run_cycle() exercises the settle phase against the iteration
    set derived from pipeline:active_market_ids. now_ts == time.time() is far past
    ENTRY_TIME + TIME_HORIZON_SEC, so OLD_ID is genuinely ready to close if visited.

    No .redis_ops rebind is needed: BaseAgent builds RedisOperations(redis_client)
    (src/agents/base.py:30) on the SAME fakeredis server the redis_ops fixture wraps, so
    seeded keys and agent reads/writes share state (same pattern as test_full_pipeline).
    """
    default_config.data_pipeline.market_ids = []  # force Redis-driven market resolution
    agent = ExecutorAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.run_cycle()
    return agent


class TestResolutionOrphanNotInActiveIdsTtlLoss:
    """A horizon-elapsed position whose market left active_market_ids is orphaned."""

    def test_orphan_position_is_NOT_settled_when_removed_from_active_ids(
        self, redis_client, default_config, redis_ops
    ):
        """Lock-in of CURRENT (unsafe) behavior: OLD_ID never visited -> position orphaned.

        settle_cycle iterates only ['new_id'] (paper_settlement.py:55-61 via
        executor_agent.py:588), so paper:position:{OLD_ID} is never settled: no
        trade:log:{OLD_ID}, no calibration, and the position is left to expire at its TTL.

        If this test ever starts failing, the failure-safe has been implemented and the
        companion xfail test below becomes the source of truth.
        """
        _seed_orphan_scenario(redis_ops)
        # Precondition: the orphan position exists and no trade logs are present yet.
        assert redis_ops.exists(paper_position(OLD_ID)) is True
        assert redis_ops.keys_scan("trade:log:*", count=50) == []

        _drive_executor_settle(redis_client, default_config, redis_ops)

        # CURRENT behavior: OLD_ID was never in the iteration set, so settlement skipped it.
        # The position remains open (it will silently vanish at its TTL — the hazard).
        assert redis_ops.exists(paper_position(OLD_ID)) is True, (
            "CURRENT behavior: settle_cycle iterates only pipeline:active_market_ids "
            "(['new_id']); the orphaned OLD_ID position is left open to expire at TTL"
        )
        # No trade log was ever written for OLD_ID — the unrecorded-position corruption.
        assert redis_ops.hash_get(trade_log(f"{OLD_ID}:1000")) == {}
        assert redis_ops.keys_scan("trade:log:*", count=50) == [], (
            "CURRENT behavior: no trade:log is written for the orphaned, resolved market"
        )
        # Calibration / learner never observe the outcome.
        assert redis_ops.hash_get(ta_calibration(OLD_ID)) == {}

    @pytest.mark.xfail(
        reason=(
            "Coverage gap (failure-safe): PaperSettlementService.settle_cycle "
            "(src/executor/paper_settlement.py:55-61) iterates only the active_market_ids "
            "list, and ExecutorAgent._settle_open_positions (executor_agent.py:584-589) "
            "feeds it pipeline:active_market_ids via _get_active_market_ids_from_redis "
            "(executor_agent.py:327-336). When a resolved market is dropped from that list "
            "while its paper:position:{old_id} is still open and horizon-elapsed, the "
            "position is never settled: no trade:log:{old_id} is written, ta:calibration is "
            "never incremented, and the position silently expires at TTL=time_horizon_sec*2 "
            "(paper_position_tracker.py:172). The failure-safe default ('a ready position "
            "must never be lost to TTL with zero trade log') requires settlement to scan "
            "ALL open paper:position:* keys (or merge resolved-but-removed ids) and settle "
            "old_id against market:{old_id}:resolution. This xfail encodes the "
            "intended-correct behavior and will XPASS once the gap is fixed."
        ),
        strict=True,
    )
    def test_orphan_position_SHOULD_be_settled_even_when_removed_from_active_ids(
        self, redis_client, default_config, redis_ops
    ):
        """Intended failure-safe: OLD_ID is settled despite leaving active_market_ids.

        Exactly one trade:log:{OLD_ID} is written, calibration is incremented, the position
        is cleared, and no NEW trade is placed on OLD_ID (it has resolved).
        """
        _seed_orphan_scenario(redis_ops)

        _drive_executor_settle(redis_client, default_config, redis_ops)

        # SHOULD: the orphaned position was settled exactly once.
        log_keys = redis_ops.keys_scan("trade:log:*", count=50)
        assert log_keys == [trade_log(f"{OLD_ID}:1000")], (
            "the resolved-but-removed market must be settled with exactly one trade:log"
        )
        log = redis_ops.hash_get(trade_log(f"{OLD_ID}:1000"))
        assert log["market_id"] == OLD_ID
        assert log["filled"] == "1"

        # SHOULD: position cleared (not left to silently expire at TTL).
        assert redis_ops.exists(paper_position(OLD_ID)) is False

        # SHOULD: calibration observed the outcome for the settled bucket.
        cal = redis_ops.hash_get(ta_calibration(OLD_ID))
        assert cal.get(f"bucket_{CALIBRATION_BUCKET}_total") == "1"
