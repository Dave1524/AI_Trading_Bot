"""Unit tests for regime-aware MetaLearner per-regime weight profiles (Story 232).

Storage-routing change ONLY: the learner now reads/writes weights keyed by the
active Polymarket regime (system:regime:current.regime), while still mirroring
every update to the aggregate learner:weights:current that all consumers read.

Acceptance criteria covered:
- AC-2: cold-start seeds learner:weights:default + each of the 5 regime keys.
- AC-3: run_cycle writes the per-regime key AND mirrors the aggregate key.
- AC-4: per-regime independence (no bleed across 50+ resolved trades) + delta cap.
- AC-5: revert scopes to active regime + mirrors; regime=None back-compat.
- AC-6: per-setup weights + weight history stay GLOBAL (no :{regime} suffix).
"""

import json
import time

import fakeredis
import pytest

from config.schema import RedisConfig
from contracts import LearnerWeights, OrderIntent, TradeLog, TradeOutcome
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_weights_current,
    learner_weights_current_regime,
    learner_weights_default,
    learner_weights_history,
    learner_weights_per_setup,
    system_regime_current,
)
from redis_layer.operations import RedisOperations

# Must match agents.learner_agent.REGIME_LABELS and weight_updater.REGIME_BASELINES keys.
REGIME_LABELS = ("trending_up", "trending_down", "ranging", "volatile", "unknown")


def _make_agent(fake_redis_server, storage_db=None):
    from agents.learner_agent import MetaLearnerAgent
    from config.loader import load_config

    config = load_config()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    rc._connected = True
    return MetaLearnerAgent(config, rc, storage_db=storage_db)


def _write_trade_log(redis_ops, trade_id, outcome, filled, ts):
    from redis_layer.keys import trade_log

    log = TradeLog(
        market_id=f"m_{trade_id}",
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=0.01,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=filled,
        timestamp_fill=ts,
    )
    redis_ops.hash_set(trade_log(trade_id), log.to_redis_hash())


def _set_regime(redis_ops, regime: str) -> None:
    redis_ops.string_set(system_regime_current(), json.dumps({"regime": regime}))


def _write_win_batch(redis_ops, n: int, prefix: str = "win") -> None:
    now = time.time()
    for i in range(n):
        _write_trade_log(redis_ops, f"{prefix}_{i}", TradeOutcome.WIN, filled=True, ts=now - i)


def _write_alternating_batch(redis_ops, n: int, prefix: str = "alt") -> None:
    """Alternating WIN/LOSS => win rate 0.50: below every regime baseline (so the
    weight update applies -delta) yet a small enough drop that the circuit breaker
    (>=0.10 drop vs the 0.53 health baseline) does NOT trip."""
    now = time.time()
    for i in range(n):
        outcome = TradeOutcome.WIN if i % 2 == 0 else TradeOutcome.LOSS
        _write_trade_log(redis_ops, f"{prefix}_{i}", outcome, filled=True, ts=now - i)


def _default_profile(agent) -> LearnerWeights:
    return LearnerWeights(
        ta=agent._learning.ta_default,
        narrative=agent._learning.narrative_default,
        learner=agent._learning.learner_default,
    )


# ----------------------------------------------------------------------------
# AC-2: cold start
# ----------------------------------------------------------------------------
def test_cold_start_seeds_default_and_all_regimes(fake_redis_server):
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    expected = _default_profile(agent).to_redis_hash()

    agent._initialize()

    # Default seed key matches the default profile.
    assert redis_ops.hash_get(learner_weights_default()) == expected
    # Every one of the 5 regime keys seeded from the default profile.
    for r in REGIME_LABELS:
        assert redis_ops.hash_get(learner_weights_current_regime(r)) == expected
    # Back-compat: aggregate key still seeded.
    assert redis_ops.hash_get(learner_weights_current()) == expected


def test_cold_start_does_not_overwrite_existing_regime_key(fake_redis_server):
    """If a regime key already holds a (non-default) value, _initialize leaves it."""
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    custom = LearnerWeights(ta=1.0, narrative=0.0, learner=0.42)
    redis_ops.hash_set(learner_weights_current_regime("ranging"), custom.to_redis_hash())

    agent._initialize()

    assert redis_ops.hash_get(learner_weights_current_regime("ranging")) == custom.to_redis_hash()


# ----------------------------------------------------------------------------
# AC-3: run_cycle writes regime key AND mirrors aggregate
# ----------------------------------------------------------------------------
def test_run_cycle_writes_regime_key_and_mirrors_aggregate(fake_redis_server):
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    agent._initialize()
    _set_regime(redis_ops, "trending_up")
    _write_win_batch(redis_ops, 60)

    agent.run_cycle()

    regime_w = redis_ops.hash_get(learner_weights_current_regime("trending_up"))
    aggregate_w = redis_ops.hash_get(learner_weights_current())
    # Learner weight advanced from the cold-start default (0.0 -> +delta).
    assert float(regime_w["learner"]) > agent._learning.learner_default
    assert float(regime_w["learner"]) <= 1.0
    # Aggregate mirror is field-for-field identical to the regime key.
    assert aggregate_w == regime_w


# ----------------------------------------------------------------------------
# AC-4: per-regime independence (no bleed) + delta cap
# ----------------------------------------------------------------------------
def test_per_regime_independence_no_bleed(fake_redis_server):
    """50+ synthetic resolved trades under one regime must not touch other regimes."""
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    agent._initialize()
    default_hash = _default_profile(agent).to_redis_hash()

    _set_regime(redis_ops, "trending_up")
    _write_win_batch(redis_ops, 60)
    agent.run_cycle()

    max_delta = agent._learning.learning_max_weight_delta
    moved = redis_ops.hash_get(learner_weights_current_regime("trending_up"))
    assert abs(float(moved["learner"]) - agent._learning.learner_default) <= max_delta + 1e-9

    # Every OTHER regime key is byte-identical to the seeded default profile.
    for r in REGIME_LABELS:
        if r == "trending_up":
            continue
        assert redis_ops.hash_get(learner_weights_current_regime(r)) == default_hash


def _run_single_delta_cycle(start_learner: float, batch_writer) -> tuple[float, float]:
    """Drive ONE qualifying weight-update cycle on a fresh agent and return
    (learner_after, max_delta). A fresh agent per direction avoids carrying
    last_update_trade_count across cycles (which would gate the second update)."""
    agent = _make_agent(fakeredis.FakeServer())
    redis_ops = RedisOperations(agent.redis_client)
    agent._initialize()
    start = LearnerWeights(ta=1.0, narrative=0.0, learner=start_learner)
    redis_ops.hash_set(learner_weights_current_regime("ranging"), start.to_redis_hash())
    _set_regime(redis_ops, "ranging")
    batch_writer(redis_ops, 60)
    agent.run_cycle()
    after = float(redis_ops.hash_get(learner_weights_current_regime("ranging"))["learner"])
    return after, agent._learning.learning_max_weight_delta


def test_per_regime_delta_cap_positive_and_negative():
    """One qualifying update moves learner by exactly +/-learning_max_weight_delta, clamped [0,1]."""
    # Winning batch (win rate 1.0 > baseline) -> +delta.
    after_up, max_delta = _run_single_delta_cycle(0.5, _write_win_batch)
    assert after_up == pytest.approx(0.5 + max_delta)
    assert 0.0 <= after_up <= 1.0

    # Below-baseline batch (win rate 0.50) -> -delta. An all-loss batch would trip the
    # circuit breaker and revert instead of updating, so use an alternating batch whose
    # drop is < the 0.10 circuit-breaker threshold.
    after_dn, _ = _run_single_delta_cycle(0.5, _write_alternating_batch)
    assert after_dn == pytest.approx(0.5 - max_delta)
    assert 0.0 <= after_dn <= 1.0


# ----------------------------------------------------------------------------
# AC-5: revert scoping + regime=None back-compat
# ----------------------------------------------------------------------------
def test_revert_scopes_to_active_regime_and_mirrors(fake_redis_server):
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    agent._initialize()

    # Populate global history: prior entry (revert target) then current entry.
    prior = LearnerWeights(ta=1.0, narrative=0.0, learner=0.20)
    newer = LearnerWeights(ta=1.0, narrative=0.0, learner=0.40)
    redis_ops.list_push(learner_weights_history(), json.dumps(prior.to_redis_hash()))
    redis_ops.list_push(learner_weights_history(), json.dumps(newer.to_redis_hash()))

    current = LearnerWeights(ta=1.0, narrative=0.0, learner=0.40)
    agent._revert_weights(current, regime="ranging")

    reverted = redis_ops.hash_get(learner_weights_current_regime("ranging"))
    assert float(reverted["learner"]) == pytest.approx(0.20)
    # Aggregate mirrors the reverted value.
    assert redis_ops.hash_get(learner_weights_current()) == reverted
    # Other regime keys untouched (still the seeded default).
    default_hash = _default_profile(agent).to_redis_hash()
    assert redis_ops.hash_get(learner_weights_current_regime("volatile")) == default_hash


def test_regime_none_back_compat_no_per_regime_key(fake_redis_server):
    """No system:regime:current set -> legacy single-key behaviour, no per-regime key created."""
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    # NOTE: do NOT call _initialize() here (it would seed every regime key);
    # we want to prove run_cycle never CREATES a per-regime key when regime is None.
    redis_ops.hash_set(learner_weights_current(), _default_profile(agent).to_redis_hash())
    _write_win_batch(redis_ops, 60)

    agent.run_cycle()

    # Aggregate updated.
    aggregate = redis_ops.hash_get(learner_weights_current())
    assert float(aggregate["learner"]) > agent._learning.learner_default
    # No per-regime key was created for any label.
    for r in REGIME_LABELS:
        assert not redis_ops.exists(learner_weights_current_regime(r))


def test_revert_regime_none_writes_only_aggregate(fake_redis_server):
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    prior = LearnerWeights(ta=1.0, narrative=0.0, learner=0.15)
    newer = LearnerWeights(ta=1.0, narrative=0.0, learner=0.35)
    redis_ops.list_push(learner_weights_history(), json.dumps(prior.to_redis_hash()))
    redis_ops.list_push(learner_weights_history(), json.dumps(newer.to_redis_hash()))

    current = LearnerWeights(ta=1.0, narrative=0.0, learner=0.35)
    agent._revert_weights(current)  # regime defaults to None

    assert float(redis_ops.hash_get(learner_weights_current())["learner"]) == pytest.approx(0.15)
    for r in REGIME_LABELS:
        assert not redis_ops.exists(learner_weights_current_regime(r))


def test_unknown_regime_falls_back_to_aggregate(fake_redis_server):
    """A malformed regime label must NOT create a junk per-regime key."""
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    redis_ops.hash_set(learner_weights_current(), _default_profile(agent).to_redis_hash())
    _set_regime(redis_ops, "garbage_regime")
    _write_win_batch(redis_ops, 60)

    agent.run_cycle()

    assert float(redis_ops.hash_get(learner_weights_current())["learner"]) > agent._learning.learner_default
    assert not redis_ops.exists(learner_weights_current_regime("garbage_regime"))


# ----------------------------------------------------------------------------
# AC-6: per-setup weights + history stay GLOBAL
# ----------------------------------------------------------------------------
def test_per_setup_and_history_stay_global(fake_redis_server):
    agent = _make_agent(fake_redis_server)
    redis_ops = RedisOperations(agent.redis_client)
    agent._initialize()
    _set_regime(redis_ops, "trending_up")

    # Drive a qualifying batch tagged with a known setup so per-setup updates fire.
    now = time.time()
    for i in range(60):
        from redis_layer.keys import trade_log

        log = TradeLog(
            market_id=f"m_setup_{i}",
            direction="YES",
            size=10.0,
            outcome=TradeOutcome.WIN,
            pnl_pct=0.01,
            timestamp_placed=now - i,
            expected_cost_bps=50.0,
            realized_cost_bps=50.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=now - i,
            setup_id="wyckoff_spring",
        )
        redis_ops.hash_set(trade_log(f"setup_{i}"), log.to_redis_hash())

    agent.run_cycle()

    # History list is global — no :{regime} suffix key exists for it.
    assert redis_ops.exists(learner_weights_history())
    for r in REGIME_LABELS:
        assert not redis_ops.exists(f"{learner_weights_history()}:{r}")

    # Per-setup key is global (no regime suffix); regime-suffixed variant must not exist.
    setup_key = learner_weights_per_setup("wyckoff_spring")
    assert redis_ops.exists(setup_key)
    for r in REGIME_LABELS:
        assert not redis_ops.exists(f"{setup_key}:{r}")
