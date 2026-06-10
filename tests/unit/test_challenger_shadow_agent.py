"""Story 243 — MetaLearnerAgent champion/challenger wiring.

Covers staging (champion frozen), out-of-sample sample recording, the promotion
gate (insufficient / significant / non-significant), promotion through the Story
242 provenance path, idempotency, and the unchanged direct-write path when the
feature is disabled.
"""

import copy
import json
import time

import fakeredis
import pytest

from config.loader import load_config
from config.schema import RedisConfig
from contracts import LearnerWeights, OrderIntent, TradeLog, TradeOutcome
from learner.evaluation import (
    COMPARISON_CHALLENGER_BETTER,
    COMPARISON_CHAMPION_BETTER,
    ActiveChallenger,
    ShadowSample,
)
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_challenger_current,
    learner_weights_current,
    learner_weights_current_regime,
    learner_weights_history,
    system_regime_current,
)
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager


def _make_agent(fake_redis_server, storage_db=None, **learning_overrides):
    from agents.learner_agent import MetaLearnerAgent

    config = copy.deepcopy(load_config())
    for key, value in learning_overrides.items():
        setattr(config.learning, key, value)
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    rc._connected = True
    agent = MetaLearnerAgent(config, rc, storage_db=storage_db)
    agent._initialize()
    return agent


def _write_trade(redis_ops, trade_id, outcome, ts, *, pnl=0.01):
    from redis_layer.keys import trade_log

    log = TradeLog(
        market_id=f"m_{trade_id}",
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=pnl,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts,
        setup_id="bos_retest",
    )
    redis_ops.hash_set(trade_log(trade_id), log.to_redis_hash())


def _set_regime(redis_ops, regime="ranging"):
    redis_ops.string_set(system_regime_current(), json.dumps({"regime": regime, "atr_pct": 0.4, "confidence": 0.8}))


def _stage_active(agent, *, challenger_learner=0.05, staged_after_ts=None):
    """Manually stage a challenger so promotion/discard logic can be driven by seeded samples."""
    champion = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    challenger = LearnerWeights(ta=1.0, narrative=0.0, learner=challenger_learner)
    active = ActiveChallenger(
        challenger_id="chal_test",
        weights=challenger,
        champion_weights=champion,
        regime="ranging",
        staged_after_ts=staged_after_ts if staged_after_ts is not None else time.time() + 10_000,
        staged_after_trade_id="t_stage",
        staged_at=time.time(),
        champion_id="champ_test",
    )
    agent._challenger_store.stage_challenger(active)
    return active


def _seed_samples(agent, active, challenger_wins, champion_wins):
    idx = 0
    for _ in range(challenger_wins):
        agent._challenger_store.record_sample(
            active, _shadow("opp_%d" % idx, COMPARISON_CHALLENGER_BETTER), now=time.time()
        )
        idx += 1
    for _ in range(champion_wins):
        agent._challenger_store.record_sample(
            active, _shadow("opp_%d" % idx, COMPARISON_CHAMPION_BETTER), now=time.time()
        )
        idx += 1


def _shadow(opp_id, comparison):
    return ShadowSample(
        opportunity_id=opp_id,
        market_id="m_" + opp_id,
        regime="ranging",
        setup_id="bos_retest",
        ts=1000.0,
        champion_id="champ_test",
        challenger_id="chal_test",
        champion_decision=True,
        champion_confidence=0.58,
        challenger_decision=False if comparison == COMPARISON_CHALLENGER_BETTER else True,
        challenger_confidence=0.58,
        outcome="win",
        pnl_pct=0.01,
        comparison=comparison,
    )


# --------------------------------------------------------------------------
def test_challenger_disabled_keeps_direct_write(fake_redis_server):
    """Regression guard: default (disabled) path still writes the champion directly."""
    agent = _make_agent(fake_redis_server, challenger_enabled=False, learning_update_interval=10)
    ops = RedisOperations(agent.redis_client)
    _set_regime(ops)
    now = time.time()
    for i in range(15):
        _write_trade(ops, f"w_{i:02d}", TradeOutcome.WIN, now - 100 + i)

    agent.run_cycle()

    weights = ops.hash_get(learner_weights_current())
    assert float(weights["learner"]) > 0.0  # champion updated directly
    assert ops.string_get(learner_challenger_current()) is None  # no challenger staged


def test_enabled_stages_challenger_and_freezes_champion(fake_redis_server):
    agent = _make_agent(
        fake_redis_server, challenger_enabled=True, learning_update_interval=10
    )
    ops = RedisOperations(agent.redis_client)
    _set_regime(ops)
    before = ops.hash_get(learner_weights_current())
    now = time.time()
    for i in range(15):
        _write_trade(ops, f"w_{i:02d}", TradeOutcome.WIN, now - 100 + i)

    agent.run_cycle()

    # Champion is frozen; a challenger is staged in shadow.
    assert ops.hash_get(learner_weights_current()) == before
    assert ops.hash_get(learner_weights_current_regime("ranging")) == before
    active = agent._challenger_store.get_active_challenger()
    assert active is not None
    assert float(active.weights.learner) > float(before["learner"])


def test_oos_sample_recorded_without_writing_current(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "ch.db"))
    db.initialize()
    agent = _make_agent(
        fake_redis_server, db, challenger_enabled=True, learning_update_interval=10
    )
    ops = RedisOperations(agent.redis_client)
    _set_regime(ops)
    now = time.time()
    # In-sample window: 15 wins to trigger staging.
    for i in range(15):
        _write_trade(ops, f"w_{i:02d}", TradeOutcome.WIN, now - 1000 + i)
    agent.run_cycle()  # stages challenger
    before = ops.hash_get(learner_weights_current())
    active = agent._challenger_store.get_active_challenger()
    assert active is not None

    # Out-of-sample settled opportunity (ts strictly after staging boundary).
    _write_trade(ops, "oos_1", TradeOutcome.LOSS, now + 50, pnl=-0.02)
    agent.run_cycle()

    samples = agent._challenger_store.get_samples(active.challenger_id)
    assert any(s.opportunity_id == "oos_1" for s in samples)
    assert ops.hash_get(learner_weights_current()) == before  # champion never written


def test_insufficient_samples_does_not_promote(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "ch.db"))
    db.initialize()
    agent = _make_agent(
        fake_redis_server, db, challenger_enabled=True, challenger_min_samples=20
    )
    ops = RedisOperations(agent.redis_client)
    _set_regime(ops)
    before = ops.hash_get(learner_weights_current())
    # Stage with a past boundary so the live trade below counts as a fresh OOS sample.
    active = _stage_active(agent, staged_after_ts=time.time() - 100)
    _seed_samples(agent, active, challenger_wins=5, champion_wins=0)
    _write_trade(ops, "live_1", TradeOutcome.WIN, time.time())  # fresh out-of-sample evidence

    agent.run_cycle()

    assert agent._challenger_store.get_active_challenger() is not None  # still gathering
    assert ops.hash_get(learner_weights_current()) == before
    row = dict(
        db.execute(
            "SELECT * FROM challenger_decisions ORDER BY id DESC LIMIT 1"
        ).fetchone()
    )
    assert row["reason"] == "insufficient_samples"
    assert row["promote"] == 0


def test_significant_challenger_promotes_via_provenance(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "ch.db"))
    db.initialize()
    agent = _make_agent(
        fake_redis_server, db, challenger_enabled=True, challenger_min_samples=5
    )
    ops = RedisOperations(agent.redis_client)
    _set_regime(ops)
    active = _stage_active(agent, challenger_learner=0.05)
    _seed_samples(agent, active, challenger_wins=9, champion_wins=1)
    _write_trade(ops, "live_1", TradeOutcome.WIN, time.time())

    agent.run_cycle()

    # Champion now equals the challenger weights, on both regime and aggregate keys.
    weights = ops.hash_get(learner_weights_current())
    assert float(weights["learner"]) == pytest.approx(0.05)
    assert ops.hash_get(learner_weights_current_regime("ranging")) == weights
    # Promotion went through the Story 242 provenance path (SQLite + Redis history).
    hist_row = dict(
        db.execute(
            "SELECT * FROM learner_weight_history WHERE trigger = 'challenger_promotion' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    )
    assert hist_row["regime"] == "ranging"
    redis_hist = json.loads(ops.list_range(learner_weights_history(), -1, -1)[0])
    assert redis_hist["trigger"] == "challenger_promotion"
    assert redis_hist["challenger_id"] == "chal_test"
    # Challenger cleared after promotion.
    assert agent._challenger_store.get_active_challenger() is None


def test_non_significant_challenger_discarded(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "ch.db"))
    db.initialize()
    agent = _make_agent(
        fake_redis_server, db, challenger_enabled=True, challenger_min_samples=5
    )
    ops = RedisOperations(agent.redis_client)
    _set_regime(ops)
    before = ops.hash_get(learner_weights_current())
    active = _stage_active(agent)
    _seed_samples(agent, active, challenger_wins=6, champion_wins=4)  # edge but not significant
    _write_trade(ops, "live_1", TradeOutcome.WIN, time.time())

    agent.run_cycle()

    assert agent._challenger_store.get_active_challenger() is None  # discarded
    assert ops.hash_get(learner_weights_current()) == before  # champion unchanged
    row = dict(
        db.execute(
            "SELECT * FROM challenger_decisions WHERE entry_type = 'rejection' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    )
    assert row["reason"] == "not_significant"


def test_no_duplicate_promotion_on_rerun(fake_redis_server, tmp_path):
    db = DatabaseManager(str(tmp_path / "ch.db"))
    db.initialize()
    agent = _make_agent(
        fake_redis_server,
        db,
        challenger_enabled=True,
        challenger_min_samples=5,
        learning_update_interval=10_000,  # prevent re-staging on the rerun
    )
    ops = RedisOperations(agent.redis_client)
    _set_regime(ops)
    active = _stage_active(agent)
    _seed_samples(agent, active, challenger_wins=9, champion_wins=1)
    _write_trade(ops, "live_1", TradeOutcome.WIN, time.time())

    agent.run_cycle()  # promotes
    agent.run_cycle()  # rerun must not re-promote

    promo_count = db.execute(
        "SELECT COUNT(*) AS c FROM learner_weight_history WHERE trigger = 'challenger_promotion'"
    ).fetchone()["c"]
    assert promo_count == 1
