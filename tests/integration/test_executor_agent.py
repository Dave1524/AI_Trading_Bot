"""Integration tests for Executor agent: Redis read/write, paper mode, trade log (AC-02, AC-05, AC-06)."""

import pytest
from contracts import (
    StrategySignal,
    RiskPortfolioState,
    LearnerWeights,
    MarketState,
    OrderIntent,
    InvalidationRules,
)
from redis_layer.keys import risk_portfolio, signal_ta, learner_weights_current, system_data_stale, market_odds
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent
from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import trade_log as trade_log_key
from tests.conftest import redis_client, default_config


def _seed_ta_signal(redis_ops: RedisOperations, market_id: str, confidence: float = 0.70, ev_bps: float = 250.0) -> None:
    signal = StrategySignal(
        market_state=MarketState.RANGE,
        setup_id="wyckoff_spring",
        direction="YES",
        probability=0.65,
        confidence=confidence,
        expected_edge_bps=100.0,
        expected_cost_bps=50.0,
        ev_after_costs_bps=ev_bps,
        expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(),
        order_intent=OrderIntent.MAKER_LIMIT,
        tags=[],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())


def _seed_risk_approved(redis_ops: RedisOperations, max_size_pct: float = 0.003) -> None:
    import time
    state = RiskPortfolioState(
        status="approved",
        max_size_pct=max_size_pct,
        reason="ok",
        timestamp=time.time(),
    )
    redis_ops.hash_set(risk_portfolio(), state.to_redis_hash())


def _seed_risk_veto(redis_ops: RedisOperations) -> None:
    import time
    state = RiskPortfolioState(
        status="veto",
        max_size_pct=0.0,
        reason="stale",
        timestamp=time.time(),
    )
    redis_ops.hash_set(risk_portfolio(), state.to_redis_hash())


def _seed_weights(redis_ops: RedisOperations, ta: float = 1.0, narrative: float = 0.0, learner: float = 0.0) -> None:
    w = LearnerWeights(ta=ta, narrative=narrative, learner=learner)
    redis_ops.hash_set(learner_weights_current(), w.to_redis_hash())


def _seed_odds(redis_ops: RedisOperations, market_id: str, mid: float = 0.67) -> None:
    import time as _time
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01), "best_ask": str(mid + 0.01),
        "mid": str(mid), "timestamp": str(_time.time()),
    })


class TestExecutorIntegration:
    """Read Risk, TA, Learner from Redis; compute fusion; write trade log (paper mode)."""

    def test_executor_reads_redis_writes_trade_log(self, redis_client, default_config, redis_ops):
        default_config.data_pipeline.market_ids = ["m1"]
        redis_ops.string_set(system_data_stale(), "0")
        _seed_ta_signal(redis_ops, "m1", confidence=0.70, ev_bps=250.0)
        _seed_risk_approved(redis_ops, max_size_pct=0.003)
        _seed_weights(redis_ops)
        _seed_odds(redis_ops, "m1", mid=0.67)

        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()   # entry cycle
        agent.run_cycle()   # settlement cycle

        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert len(keys) >= 1
        key = keys[0]
        data = redis_ops.hash_get(key)
        assert data["market_id"] == "m1"
        assert data["direction"] == "YES"
        assert data["expected_cost_bps"]
        assert data["realized_cost_bps"]
        assert data["filled"] == "1"

    def test_executor_risk_veto_skips_orders(self, redis_client, default_config, redis_ops):
        default_config.data_pipeline.market_ids = ["m1"]
        redis_ops.string_set(system_data_stale(), "0")
        _seed_ta_signal(redis_ops, "m1", confidence=0.70)
        _seed_risk_veto(redis_ops)
        _seed_weights(redis_ops)

        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()

        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert len(keys) == 0

    def test_executor_data_stale_skips_cycle(self, redis_client, default_config, redis_ops):
        default_config.data_pipeline.market_ids = ["m1"]
        redis_ops.string_set(system_data_stale(), "1")
        _seed_ta_signal(redis_ops, "m1")
        _seed_risk_approved(redis_ops)
        _seed_weights(redis_ops)

        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()

        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert len(keys) == 0

    def test_executor_abstain_low_confidence_no_trade_log(self, redis_client, default_config, redis_ops):
        default_config.data_pipeline.market_ids = ["m1"]
        redis_ops.string_set(system_data_stale(), "0")
        _seed_ta_signal(redis_ops, "m1", confidence=0.50)
        _seed_risk_approved(redis_ops)
        _seed_weights(redis_ops)

        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()

        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert len(keys) == 0

    def test_executor_consumption_rule_fail_no_trade_log(self, redis_client, default_config, redis_ops):
        default_config.data_pipeline.market_ids = ["m1"]
        redis_ops.string_set(system_data_stale(), "0")
        _seed_ta_signal(redis_ops, "m1", confidence=0.70, ev_bps=2.0)
        default_config.playbook.min_edge_buffer_bps = 5.0
        _seed_risk_approved(redis_ops)
        _seed_weights(redis_ops)

        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.run_cycle()

        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert len(keys) == 0

    def test_paper_mode_uses_paper_adapter(self, redis_client, default_config, redis_ops):
        assert default_config.executor.paper_mode is True
        default_config.data_pipeline.market_ids = ["m1"]
        redis_ops.string_set(system_data_stale(), "0")
        _seed_ta_signal(redis_ops, "m1", confidence=0.70, ev_bps=250.0)
        _seed_risk_approved(redis_ops)
        _seed_weights(redis_ops)
        _seed_odds(redis_ops, "m1", mid=0.67)

        agent = ExecutorAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        assert agent._clob_adapter is not None
        agent.run_cycle()   # entry cycle
        agent.run_cycle()   # settlement cycle
        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert len(keys) >= 1
