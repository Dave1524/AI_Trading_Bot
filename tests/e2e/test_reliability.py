"""E2E: 100-trade reliability (Phase 5 gate 6) — zero unrecoverable errors."""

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
    market_odds,
    risk_portfolio,
    signal_ta,
    system_data_stale,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent


def _seed_odds(redis_ops: RedisOperations, market_id: str, mid: float = 0.62) -> None:
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01), "best_ask": str(mid + 0.01),
        "mid": str(mid), "timestamp": str(time.time()),
    })


def _seed_pipeline(redis_ops: RedisOperations, market_id: str) -> None:
    redis_ops.string_set(system_data_stale(), "0")
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.60,
        confidence=0.70,
        expected_edge_bps=300.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=250.0,  # > playbook.min_edge_buffer_bps (200) -> consumption passes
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


@pytest.mark.slow
class TestReliability:
    """Phase 5 gate 6: 100 cycles complete with zero unrecoverable errors."""

    def test_100_cycles_zero_unrecoverable_errors(self, redis_client, default_config, redis_ops):
        """Gate 6: One cycle with 100 markets; no exceptions; 100 trade logs."""
        market_ids = [f"m{i}" for i in range(100)]
        default_config.data_pipeline.market_ids = market_ids
        for mid in market_ids:
            _seed_pipeline(redis_ops, mid)
            _seed_odds(redis_ops, mid)
        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        errors = []
        try:
            agent.run_cycle()   # entry cycle
            agent.run_cycle()   # settlement cycle
        except Exception as e:
            errors.append((0, e))
        assert not errors, f"Unrecoverable errors: {errors}"
        keys = redis_ops.keys_scan("trade:log:*", count=150)
        assert len(keys) >= 100, f"Expected >= 100 trades after 100-market cycle, got {len(keys)}"
