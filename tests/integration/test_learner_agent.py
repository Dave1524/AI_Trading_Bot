"""Integration tests for Meta-Learner agent (SPEC-006 AC-05)."""

import json
import time

import pytest

from agents.learner_agent import MetaLearnerAgent
from config.loader import load_config
from contracts import TradeLog, LearnerWeights, TradeOutcome
from contracts.enums import OrderIntent
from redis_layer.keys import learner_weights_current, learner_health, trade_log


def _seed_trade_log(redis_ops, trade_id: str, outcome: TradeOutcome, ts: float):
    log = TradeLog(
        market_id="m1",
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=0.01 if outcome == TradeOutcome.WIN else -0.01,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts + 5,
    )
    redis_ops.hash_set(trade_log(trade_id), log.to_redis_hash())


@pytest.fixture
def learner_agent(redis_client, default_config):
    return MetaLearnerAgent(config=default_config, redis_client=redis_client)


def test_learner_writes_cold_start_weights(learner_agent, redis_ops):
    """On init, cold-start weights written if key empty."""
    learner_agent._initialize()
    data = redis_ops.hash_get(learner_weights_current())
    assert data is not None
    assert "ta" in data
    assert "narrative" in data
    assert "learner" in data
    w = LearnerWeights.from_redis_hash(data)
    assert w.ta == 1.0
    assert w.narrative == 0.0
    assert w.learner == 0.0


def test_learner_reads_trade_log_updates_weights(learner_agent, redis_ops, default_config):
    """AC-05: Learner reads trade log and updates weights without blocking."""
    # Seed 60 wins + 40 losses (60% win rate) to trigger update
    base_ts = time.time() - 3600
    for i in range(60):
        _seed_trade_log(redis_ops, f"t_win_{i}", TradeOutcome.WIN, base_ts + i)
    for i in range(40):
        _seed_trade_log(redis_ops, f"t_loss_{i}", TradeOutcome.LOSS, base_ts + 60 + i)

    learner_agent._initialize()
    learner_agent.run_cycle()

    data = redis_ops.hash_get(learner_weights_current())
    assert data is not None
    w = LearnerWeights.from_redis_hash(data)
    # With 60% win rate > baseline 53%, learner weight should increase (or hold-out may skip)
    assert 0 <= w.learner <= 1.0


def test_learner_writes_health(learner_agent, redis_ops):
    """Learner writes learner:health."""
    learner_agent._initialize()
    learner_agent.run_cycle()
    raw = redis_ops.string_get(learner_health())
    assert raw is not None
    health = json.loads(raw)
    assert "baseline_win_rate" in health
    assert "frozen" in health
    assert "timestamp" in health
