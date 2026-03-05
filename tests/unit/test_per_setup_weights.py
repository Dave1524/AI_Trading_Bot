"""Unit tests for PR-M per-setup learner weights."""

import time

from agents.executor_agent import ExecutorAgent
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
from learner.weight_updater import compute_per_setup_weight_updates
from redis_layer.keys import (
    learner_weights_current,
    learner_weights_per_setup,
    market_odds,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)


def _trade(i: int, setup_id: str, outcome: TradeOutcome) -> TradeLog:
    ts = time.time() - 1000 + i
    return TradeLog(
        market_id=f"m{i}",
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=0.01 if outcome == TradeOutcome.WIN else -0.01,
        timestamp_placed=ts,
        expected_cost_bps=10.0,
        realized_cost_bps=10.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts + 1,
        setup_id=setup_id,
    )


def test_compute_per_setup_weight_updates_returns_setup_weights(default_config):
    default_config.learning.learning_update_interval = 50
    current = LearnerWeights(ta=1.0, narrative=0.0, learner=0.5)
    logs = [_trade(i, "wyckoff_spring", TradeOutcome.LOSS) for i in range(15)]
    updates = compute_per_setup_weight_updates(current, logs, default_config)
    assert "wyckoff_spring" in updates
    assert updates["wyckoff_spring"].learner < current.learner


def test_compute_per_setup_weight_updates_excludes_below_min_samples(default_config):
    default_config.learning.learning_update_interval = 50
    current = LearnerWeights(ta=1.0, narrative=0.0, learner=0.5)
    logs = [_trade(i, "bos_retest", TradeOutcome.WIN) for i in range(4)]
    updates = compute_per_setup_weight_updates(current, logs, default_config)
    assert "bos_retest" not in updates


def test_compute_per_setup_weight_updates_disabled_returns_empty(default_config):
    default_config.learning.per_setup_weights_enabled = False
    current = LearnerWeights(ta=1.0, narrative=0.0, learner=0.5)
    logs = [_trade(i, "wyckoff_spring", TradeOutcome.WIN) for i in range(15)]
    assert compute_per_setup_weight_updates(current, logs, default_config) == {}


def _seed_executor_market(redis_ops, market_id: str) -> None:
    redis_ops.string_set(system_data_stale(), "0")
    redis_ops.hash_set(
        risk_portfolio(),
        RiskPortfolioState(
            status="approved",
            max_size_pct=0.003,
            reason="ok",
            timestamp=time.time(),
        ).to_redis_hash(),
    )
    redis_ops.hash_set(
        learner_weights_current(),
        LearnerWeights(ta=1.0, narrative=0.0, learner=0.9).to_redis_hash(),
    )
    redis_ops.hash_set(
        market_odds(market_id),
        {"best_bid": "0.64", "best_ask": "0.66", "mid": "0.65", "timestamp": str(time.time())},
    )
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.8,
        expected_edge_bps=100.0,
        expected_cost_bps=10.0,
        ev_after_costs_bps=90.0,
        expected_fill_prob=1.0,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=["wyckoff_spring"],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())


def test_executor_uses_per_setup_weights_when_available(
    redis_client, redis_ops, default_config, monkeypatch
):
    market_id = "m1"
    default_config.data_pipeline.market_ids = [market_id]
    _seed_executor_market(redis_ops, market_id)
    redis_ops.hash_set(
        learner_weights_per_setup("wyckoff_spring"),
        LearnerWeights(ta=0.8, narrative=0.1, learner=0.2).to_redis_hash(),
    )
    captured = {}

    class _Fused:
        direction = None
        confidence = 0.0

    def _fake_fuse(_ta, _narr, weights, _min_conf):
        captured["weights"] = weights
        return _Fused()

    monkeypatch.setattr("agents.executor_agent.fuse_signal", _fake_fuse)
    agent = ExecutorAgent(default_config, redis_client)
    agent._initialize()
    agent.run_cycle()
    assert captured["weights"].learner == 0.2


def test_executor_falls_back_to_global_weights_when_per_setup_missing(
    redis_client, redis_ops, default_config, monkeypatch
):
    market_id = "m1"
    default_config.data_pipeline.market_ids = [market_id]
    _seed_executor_market(redis_ops, market_id)
    captured = {}

    class _Fused:
        direction = None
        confidence = 0.0

    def _fake_fuse(_ta, _narr, weights, _min_conf):
        captured["weights"] = weights
        return _Fused()

    monkeypatch.setattr("agents.executor_agent.fuse_signal", _fake_fuse)
    agent = ExecutorAgent(default_config, redis_client)
    agent._initialize()
    agent.run_cycle()
    assert captured["weights"].learner == 0.9
