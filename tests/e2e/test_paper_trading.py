"""E2E: Paper trading volume and win rate (Phase 5 gates 3, 4)."""

import random
import time

import pytest
from contracts import (
    LearnerWeights,
    MarketState,
    OrderIntent,
    RiskPortfolioState,
    StrategySignal,
    InvalidationRules,
)
from redis_layer.keys import (
    learner_weights_current,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent
from tests.conftest import redis_client, default_config


def _seed_pipeline(redis_ops: RedisOperations, market_id: str, probability: float = 0.60) -> None:
    redis_ops.string_set(system_data_stale(), "0")
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=probability,
        confidence=0.70,
        expected_edge_bps=100.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=50.0,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())
    state = RiskPortfolioState(status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time())
    redis_ops.hash_set(risk_portfolio(), state.to_redis_hash())
    w = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), w.to_redis_hash())


class TestPaperTrading:
    """Phase 5 gate 3: 500+ paper trades; gate 4: win rate vs break-even."""

    def test_trade_count_500_paper_trades_completed(self, redis_client, default_config, redis_ops):
        """Gate 3: One cycle with 500 markets produces 500 trade logs."""
        market_ids = [f"m{i}" for i in range(500)]
        default_config.data_pipeline.market_ids = market_ids
        for mid in market_ids:
            _seed_pipeline(redis_ops, mid, probability=0.60)
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()
        keys = redis_ops.keys_scan("trade:log:*", count=600)
        assert len(keys) >= 500, f"Expected >= 500 trades, got {len(keys)}"

    def test_win_rate_above_break_even_over_500_trades(self, redis_client, default_config, redis_ops):
        """Gate 4: With deterministic seed, 500 trades at 60% prob should yield win rate >= 53%."""
        random.seed(42)
        market_ids = [f"m{i}" for i in range(500)]
        default_config.data_pipeline.market_ids = market_ids
        for mid in market_ids:
            _seed_pipeline(redis_ops, mid, probability=0.60)
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()
        keys = redis_ops.keys_scan("trade:log:*", count=600)
        assert len(keys) >= 500
        wins = 0
        for k in keys[:500]:
            data = redis_ops.hash_get(k)
            if data.get("outcome") == "win":
                wins += 1
        win_rate = wins / 500.0
        assert win_rate >= 0.53, f"Win rate {win_rate:.2%} below break-even 53%"
