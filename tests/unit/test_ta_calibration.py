"""Unit tests for PR-M TA calibration behavior."""

import time

from agents.executor_agent import ExecutorAgent
from agents.ta_agent import TechnicalAnalystAgent
from contracts import InvalidationRules, LearnerWeights, MarketState, OrderIntent, RiskPortfolioState, StrategySignal
from redis_layer.keys import (
    learner_weights_current,
    market_odds,
    paper_position,
    risk_portfolio,
    signal_ta,
    system_data_stale,
    ta_calibration,
)


def _seed_base_executor_inputs(redis_ops, market_id: str) -> None:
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
        LearnerWeights(ta=1.0, narrative=0.0, learner=0.0).to_redis_hash(),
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
        invalidations=InvalidationRules(time_in_trade_exit_sec=120),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=["wyckoff_spring"],
    )
    raw = signal.to_redis_hash()
    raw["calibration_bucket"] = "3"
    redis_ops.hash_set(signal_ta(market_id), raw)


def test_apply_calibration_blends_with_sufficient_samples(redis_client, default_config, redis_ops):
    agent = TechnicalAnalystAgent(default_config, redis_client)
    redis_ops.hash_set(ta_calibration("m1"), {"bucket_3_total": "10", "bucket_3_wins": "7"})
    idx, samples, final_prob = agent._apply_calibration("m1", 0.35)
    assert idx == 3
    assert samples == 10
    assert abs(final_prob - 0.455) < 1e-6


def test_apply_calibration_disabled_uses_raw(redis_client, default_config):
    default_config.ta_agent.ta_calibration_enabled = False
    agent = TechnicalAnalystAgent(default_config, redis_client)
    idx, samples, final_prob = agent._apply_calibration("m1", 0.35)
    assert idx == 3
    assert samples == 0
    assert final_prob == 0.35


def test_apply_calibration_insufficient_samples_uses_raw(redis_client, default_config, redis_ops):
    agent = TechnicalAnalystAgent(default_config, redis_client)
    redis_ops.hash_set(ta_calibration("m1"), {"bucket_3_total": "9", "bucket_3_wins": "7"})
    idx, samples, final_prob = agent._apply_calibration("m1", 0.35)
    assert idx == 3
    assert samples == 9
    assert final_prob == 0.35


def test_apply_calibration_bucket_clamps_upper_bound(redis_client, default_config):
    default_config.ta_agent.ta_calibration_buckets = 10
    agent = TechnicalAnalystAgent(default_config, redis_client)
    idx, _, _ = agent._apply_calibration("m1", 1.0)
    assert idx == 9


def _backdate_position(redis_ops, market_id: str, seconds_ago: int = 400) -> None:
    """Backdate position entry_time so settlement fires (hold-window fix)."""
    key = paper_position(market_id)
    data = redis_ops.hash_get(key)
    if data:
        data["entry_time"] = str(time.time() - seconds_ago)
        redis_ops.hash_set(key, data)


def test_settlement_updates_calibration_bucket_on_win(redis_client, default_config, redis_ops):
    market_id = "m1"
    default_config.data_pipeline.market_ids = [market_id]
    # Allow EV gate to pass so we can exercise calibration side-effects.
    default_config.playbook.min_edge_buffer_bps = 0.0
    _seed_base_executor_inputs(redis_ops, market_id)
    agent = ExecutorAgent(default_config, redis_client)
    agent._initialize()

    agent.run_cycle()  # open
    redis_ops.hash_set(
        market_odds(market_id),
        {"best_bid": "0.74", "best_ask": "0.76", "mid": "0.75", "timestamp": str(time.time())},
    )
    _backdate_position(redis_ops, market_id)
    agent.run_cycle()  # settle
    cal = redis_ops.hash_get(ta_calibration(market_id))
    assert cal["bucket_3_total"] == "1"
    assert cal["bucket_3_wins"] == "1"


def test_settlement_updates_calibration_bucket_on_loss(redis_client, default_config, redis_ops):
    market_id = "m1"
    default_config.data_pipeline.market_ids = [market_id]
    default_config.playbook.min_edge_buffer_bps = 0.0
    _seed_base_executor_inputs(redis_ops, market_id)
    agent = ExecutorAgent(default_config, redis_client)
    agent._initialize()

    agent.run_cycle()
    redis_ops.hash_set(
        market_odds(market_id),
        {"best_bid": "0.54", "best_ask": "0.56", "mid": "0.55", "timestamp": str(time.time())},
    )
    _backdate_position(redis_ops, market_id)
    agent.run_cycle()
    cal = redis_ops.hash_get(ta_calibration(market_id))
    assert cal["bucket_3_total"] == "1"
    assert cal["bucket_3_wins"] == "0"


def test_settlement_calibration_window_trim(redis_client, default_config, redis_ops):
    market_id = "m1"
    default_config.data_pipeline.market_ids = [market_id]
    default_config.ta_agent.ta_calibration_window = 200
    default_config.playbook.min_edge_buffer_bps = 0.0
    _seed_base_executor_inputs(redis_ops, market_id)
    redis_ops.hash_set(
        ta_calibration(market_id),
        {"bucket_3_total": "200", "bucket_3_wins": "100"},
    )
    agent = ExecutorAgent(default_config, redis_client)
    agent._initialize()
    agent.run_cycle()
    redis_ops.hash_set(
        market_odds(market_id),
        {"best_bid": "0.74", "best_ask": "0.76", "mid": "0.75", "timestamp": str(time.time())},
    )
    _backdate_position(redis_ops, market_id)
    agent.run_cycle()
    cal = redis_ops.hash_get(ta_calibration(market_id))
    assert cal["bucket_3_total"] == "200"
    assert 0 <= int(cal["bucket_3_wins"]) <= 200
