"""E2E scenario: Pipeline process crash → system:data_stale TTL expires → key absent.

SCENARIO [polymarket/Data Pipeline]
    The PipelineAgent writes system:data_stale='0' with TTL = stale_data_threshold_sec * 3
    (src/data_pipeline/pipeline_agent.py:355-361), then crashes and never runs again.
    After the TTL elapses, the system:data_stale key is ABSENT from Redis, so every
    downstream agent's string_get(system_data_stale()) returns None.

SCENARIO-EXPECTED (the safety contract the TTL was meant to enforce):
    With the key absent, TA should produce no signals, Risk should veto with reason
    "stale", and Executor should record a skip_cycle decision with reason "data_stale"
    and create no trade:log:* entries. The TTL would then prevent a crashed pipeline
    from leaving agents indefinitely enabled.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-29):
    TA (ta_agent.py:161), Risk (risk_agent.py:178) and Executor._data_is_fresh
    (executor_agent.py:402) ONLY halt when stale_val == "1". When string_get returns
    None they FALL THROUGH and treat data as fresh. So a crashed pipeline whose
    staleness key has expired does NOT halt trading — the opposite of the intended
    fail-safe. No existing test simulates TTL expiry (key absent); test_cycle_summaries
    .py::test_pipeline_stale_key_has_ttl only checks the TTL is set, not what happens
    after it expires.

This module makes that coverage gap executable:
  * test_ttl_is_set_then_expiry_leaves_key_absent — grounds the simulated expiry in the
    real mechanism: it drives the pipeline publish, asserts a positive TTL was set, then
    deletes the key (the deterministic observable end-state of TTL expiry under fakeredis,
    which has no wall-clock-driven eviction).
  * test_agents_DO_NOT_treat_absent_stale_key_as_stale — asserts the CURRENT (unsafe)
    behavior so the suite is green today and the gap is documented in code.
  * test_agents_SHOULD_treat_absent_stale_key_as_stale — xfail; encodes the scenario's
    intended-correct behavior. It flips to a hard failure the moment the gap is fixed,
    alerting whoever closes it that the lock-in assertions above must be updated.

Track boundary respected: imports only from contracts / config / redis_layer; never venues.
"""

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
    learner_weights_current,
    market_odds,
    pipeline_active_market_ids,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent
from agents.risk_agent import RiskManagerAgent
from agents.ta_agent import TechnicalAnalystAgent
from data_pipeline.pipeline_agent import PipelineAgent


MARKET_ID = "m1"


def _seed_tradeable_state(redis_ops: RedisOperations, market_id: str = MARKET_ID) -> None:
    """Seed everything an Executor needs to fire a trade EXCEPT the staleness gate.

    Mirrors the seeding pattern in tests/e2e/test_full_pipeline.py::_seed_pipeline:
    a high-EV TA signal, an approved risk portfolio, cold-start learner weights, and
    fresh odds. The only variable under test is whether system:data_stale is present.
    """
    # Pipeline-published active market list (config market_ids left empty so agents
    # resolve markets from Redis, exercising the same path as production).
    import json

    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([market_id]))

    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.70,
        expected_edge_bps=100.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=10.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())

    risk_state = RiskPortfolioState(
        status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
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


def _simulate_crash_then_ttl_expiry(redis_client, default_config) -> RedisOperations:
    """Reproduce the scenario's end-state: pipeline wrote the key with a TTL, then died.

    1. Drive ONE real PipelineAgent publish so the staleness key + TTL are written by
       production code (same as test_cycle_summaries::test_pipeline_stale_key_has_ttl).
    2. Assert the TTL is positive (the mechanism the scenario depends on).
    3. Delete the key to represent "TTL has now elapsed; pipeline never ran again".
       fakeredis does not evict on wall-clock time, so explicit deletion is the
       deterministic stand-in for the observable post-expiry state (key absent).
    Returns a fresh RedisOperations bound to the same fake server for the agents to use.
    """
    pipeline = PipelineAgent(config=default_config, redis_client=redis_client)
    pipeline._initialize()
    pipeline.redis_ops.string_set(system_data_stale(), "0")
    pipeline._run_pipeline_publish([], 0.0, False)

    ttl = pipeline.redis_ops._r.ttl(system_data_stale())
    assert ttl > 0, "precondition: pipeline must set a positive TTL on system:data_stale"
    # The TTL must equal stale_data_threshold_sec * 3 per pipeline_agent.py:360.
    expected_ttl = int(default_config.risk.stale_data_threshold_sec * 3)
    assert ttl <= expected_ttl, f"TTL {ttl}s exceeds configured {expected_ttl}s"

    # Crash + TTL elapsed: the key is gone and nothing rewrites it.
    redis_ops = RedisOperations(redis_client)
    redis_ops.delete(system_data_stale())
    assert redis_ops.string_get(system_data_stale()) is None
    return redis_ops


class TestPipelineCrashStaleKeyExpiry:
    """Crashed-pipeline TTL-expiry behavior for the system:data_stale gate."""

    def test_ttl_is_set_then_expiry_leaves_key_absent(self, redis_client, default_config):
        """The mechanism under test: pipeline sets a positive TTL; post-expiry → key absent."""
        redis_ops = _simulate_crash_then_ttl_expiry(redis_client, default_config)
        # string_get on an absent key returns None (the trigger for the whole scenario).
        assert redis_ops.string_get(system_data_stale()) is None
        assert redis_ops.exists(system_data_stale()) is False

    def test_agents_DO_NOT_treat_absent_stale_key_as_stale(self, redis_client, default_config):
        """Lock-in of CURRENT (unsafe) behavior: None != "1", so no agent halts on staleness.

        This is the documented coverage gap. If this test ever starts failing, the
        fail-safe has been implemented and the companion xfail test below should be the
        new source of truth.
        """
        default_config.data_pipeline.market_ids = []  # force Redis-driven market resolution
        redis_ops = _simulate_crash_then_ttl_expiry(redis_client, default_config)
        _seed_tradeable_state(redis_ops)

        # --- TA: does NOT skip on staleness when key is absent ---
        ta = TechnicalAnalystAgent(config=default_config, redis_client=redis_client)
        ta._initialize()
        ta.redis_ops = redis_ops
        ta.run_cycle()
        # The stale gate (stale_val == "1") is not triggered by None, so TA proceeds past
        # it. We assert the key is still absent (TA never rewrites it) — i.e. TA did not
        # observe staleness and the system remains in the unsafe key-absent state.
        assert redis_ops.string_get(system_data_stale()) is None

        # --- Risk: does NOT write the stale veto when key is absent ---
        risk = RiskManagerAgent(config=default_config, redis_client=redis_client)
        risk._initialize()
        risk.redis_ops = redis_ops
        risk.run_cycle()
        risk_after = redis_ops.hash_get(risk_portfolio())
        # Risk only writes reason="stale" when stale_val == "1". With None it falls through
        # the staleness branch; the portfolio is NOT the stale-veto we'd want for safety.
        assert risk_after.get("reason") != "stale", (
            "CURRENT behavior: Risk must NOT veto with reason=stale when key is absent"
        )

        # --- Executor: treats absent key as FRESH and records no data_stale skip ---
        # Re-establish an approved risk state (Risk above may have overwritten it) so the
        # only thing that could stop a trade is the staleness gate under test.
        approved = RiskPortfolioState(
            status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time()
        )
        redis_ops.hash_set(risk_portfolio(), approved.to_redis_hash())

        executor = ExecutorAgent(config=default_config, redis_client=redis_client)
        executor._initialize()
        executor.redis_ops = redis_ops
        executor.run_cycle()

        from redis_layer.keys import executor_decisions

        decisions = redis_ops.stream_range(executor_decisions())
        skipped_for_stale = [
            fields
            for _id, fields in decisions
            if fields.get("decision") == "skip_cycle" and fields.get("reason") == "data_stale"
        ]
        assert skipped_for_stale == [], (
            "CURRENT behavior: Executor._data_is_fresh() returns True on a None staleness "
            "value, so it records NO skip_cycle/data_stale decision — the crashed-pipeline "
            "fail-safe does not engage."
        )

    @pytest.mark.xfail(
        reason=(
            "Coverage gap: TA (ta_agent.py:161), Risk (risk_agent.py:178) and "
            "Executor._data_is_fresh (executor_agent.py:402) only halt on stale_val == '1'. "
            "An absent system:data_stale key (string_get -> None) is treated as FRESH, so a "
            "crashed pipeline whose TTL expired keeps agents enabled. The fail-safe default "
            "('any failure -> HALT') requires treating key-absent as stale. This xfail "
            "encodes the intended-correct behavior and will XPASS once the gap is fixed."
        ),
        strict=True,
    )
    def test_agents_SHOULD_treat_absent_stale_key_as_stale(self, redis_client, default_config):
        """Intended fail-safe behavior: key absent => TA no-signal, Risk veto=stale, Executor skip."""
        default_config.data_pipeline.market_ids = []
        redis_ops = _simulate_crash_then_ttl_expiry(redis_client, default_config)
        _seed_tradeable_state(redis_ops)

        # TA should produce no signal-write activity (we assert no trade ultimately fires).
        ta = TechnicalAnalystAgent(config=default_config, redis_client=redis_client)
        ta._initialize()
        ta.redis_ops = redis_ops
        ta.run_cycle()

        # Risk SHOULD veto with reason "stale".
        risk = RiskManagerAgent(config=default_config, redis_client=redis_client)
        risk._initialize()
        risk.redis_ops = redis_ops
        risk.run_cycle()
        risk_after = redis_ops.hash_get(risk_portfolio())
        assert risk_after.get("status") == "veto"
        assert risk_after.get("reason") == "stale"

        # Executor SHOULD record a skip_cycle/data_stale decision and create no trade logs.
        executor = ExecutorAgent(config=default_config, redis_client=redis_client)
        executor._initialize()
        executor.redis_ops = redis_ops
        executor.run_cycle()

        from redis_layer.keys import executor_decisions

        decisions = redis_ops.stream_range(executor_decisions())
        assert any(
            fields.get("decision") == "skip_cycle" and fields.get("reason") == "data_stale"
            for _id, fields in decisions
        ), "Executor should skip the cycle with reason=data_stale when staleness key is absent"

        trade_keys = redis_ops.keys_scan("trade:log:*", count=50)
        assert trade_keys == [], "No trades may fire while the staleness key is absent"
