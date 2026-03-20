"""Integration test for PR-M calibration and per-setup learner writes."""

import time

from agents.executor_agent import ExecutorAgent
from agents.learner_agent import MetaLearnerAgent
from agents.ta_agent import TechnicalAnalystAgent
from contracts import InvalidationRules, LearnerWeights, MarketState, OrderIntent, RiskPortfolioState, StrategySignal, TradeLog, TradeOutcome
from redis_layer.keys import (
    learner_weights_current,
    learner_weights_per_setup,
    market_odds,
    paper_position,
    risk_portfolio,
    signal_ta,
    system_data_stale,
    ta_calibration,
    trade_log,
)


def _seed_executor_cycle_inputs(redis_ops, market_id: str) -> None:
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
    ta = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=0.8,
        expected_edge_bps=260.0,
        expected_cost_bps=10.0,
        ev_after_costs_bps=250.0,
        expected_fill_prob=1.0,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=["wyckoff_spring"],
    )
    ta_raw = ta.to_redis_hash()
    ta_raw["calibration_bucket"] = "3"
    redis_ops.hash_set(signal_ta(market_id), ta_raw)


def _backdate_position_for_settlement(redis_ops, market_id: str, seconds_ago: int = 400) -> None:
    """Backdate position entry_time so settlement fires (hold-window fix)."""
    key = paper_position(market_id)
    data = redis_ops.hash_get(key)
    if data:
        data["entry_time"] = str(time.time() - seconds_ago)
        redis_ops.hash_set(key, data)


def _seed_trade_logs(redis_ops, count: int) -> None:
    now = time.time() - 600
    for i in range(count):
        item = TradeLog(
            market_id=f"m{i}",
            direction="YES",
            size=10.0,
            outcome=TradeOutcome.WIN,
            pnl_pct=0.01,
            timestamp_placed=now + i,
            expected_cost_bps=10.0,
            realized_cost_bps=10.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=now + i + 1,
            setup_id="wyckoff_spring",
        )
        redis_ops.hash_set(trade_log(f"seed_{i}"), item.to_redis_hash())


def test_calibration_and_per_setup_flow(redis_client, redis_ops, default_config):
    market_id = "m1"
    default_config.data_pipeline.market_ids = [market_id]
    default_config.learning.learning_update_interval = 10

    # 1) TA calibration blend path
    ta_agent = TechnicalAnalystAgent(default_config, redis_client)
    redis_ops.hash_set(ta_calibration(market_id), {"bucket_3_total": "12", "bucket_3_wins": "9"})
    _, samples, blended = ta_agent._apply_calibration(market_id, 0.35)
    assert samples == 12
    assert blended != 0.35

    # 2) Executor settlement increments calibration bucket
    _seed_executor_cycle_inputs(redis_ops, market_id)
    ex = ExecutorAgent(default_config, redis_client)
    ex._initialize()
    ex.run_cycle()  # open
    redis_ops.hash_set(
        market_odds(market_id),
        {"best_bid": "0.74", "best_ask": "0.76", "mid": "0.75", "timestamp": str(time.time())},
    )
    _backdate_position_for_settlement(redis_ops, market_id)
    ex.run_cycle()  # settle
    cal = redis_ops.hash_get(ta_calibration(market_id))
    assert int(cal["bucket_3_total"]) >= 13

    # 3) Learner writes per-setup weights
    _seed_trade_logs(redis_ops, 15)
    learner = MetaLearnerAgent(default_config, redis_client)
    learner._initialize()
    learner.run_cycle()
    per_setup = redis_ops.hash_get(learner_weights_per_setup("wyckoff_spring"))
    assert per_setup is not None
    assert "learner" in per_setup
