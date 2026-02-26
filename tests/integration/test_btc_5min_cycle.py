"""Integration test: BTC 5-min cycle with mock Gamma API."""

import json
import time
import pytest
import fakeredis

from config.schema import GlobalConfig, RedisConfig
from redis_layer.client import RedisClient
from redis_layer.keys import (
    pipeline_lifecycle, pipeline_active_market_ids,
    system_data_stale, signal_ta, risk_portfolio, learner_weights_current,
    market_odds,
)
from redis_layer.operations import RedisOperations
from contracts import (
    StrategySignal, MarketState, InvalidationRules,
    OrderIntent, RiskPortfolioState, LearnerWeights,
)
from data_pipeline.market_lifecycle import MarketLifecycle, LifecycleState
from agents.executor_agent import ExecutorAgent
from executor import PaperClobAdapter


@pytest.fixture
def fake_redis_server():
    return fakeredis.FakeServer()


@pytest.fixture
def redis_client(fake_redis_server):
    config = RedisConfig()
    client = RedisClient(config)
    client._client = fakeredis.FakeRedis(server=fake_redis_server, decode_responses=True)
    client._connected = True
    return client


@pytest.fixture
def redis_ops(redis_client):
    return RedisOperations(redis_client)


def _seed_odds(redis_ops, market_id, mid=0.67):
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": str(mid - 0.01), "best_ask": str(mid + 0.01),
        "mid": str(mid), "timestamp": str(time.time()),
    })


def _setup_trading_state(redis_ops, market_id):
    redis_ops.string_set(system_data_stale(), "0")
    risk = RiskPortfolioState(status="approved", max_size_pct=0.003, reason="ok", timestamp=time.time())
    redis_ops.hash_set(risk_portfolio(), risk.to_redis_hash())
    weights = LearnerWeights(ta=1.0, narrative=0.0, learner=0.0)
    redis_ops.hash_set(learner_weights_current(), weights.to_redis_hash())
    signal = StrategySignal(
        market_state=MarketState.RANGE, setup_id="wyckoff_spring",
        direction="YES", probability=0.65, confidence=0.70,
        expected_edge_bps=150.0, expected_cost_bps=50.0,
        ev_after_costs_bps=100.0, expected_fill_prob=0.85,
        time_horizon_sec=300,
        invalidations=InvalidationRules(price_below=0.45, price_above=0.75, time_expiry_sec=600),
        order_intent=OrderIntent.MAKER_LIMIT, tags=["wyckoff_spring"],
    )
    redis_ops.hash_set(signal_ta(market_id), signal.to_redis_hash())
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([market_id]))


class TestBtc5MinCycle:
    def test_executor_trades_in_trading_state(self, redis_client, redis_ops):
        """Executor processes orders when lifecycle is in 'trading' state."""
        market_id = "btc-up-5min-001"
        _setup_trading_state(redis_ops, market_id)

        # Set lifecycle to trading
        lc = MarketLifecycle()
        lc.activate_market(market_id, time.time() + 300)
        redis_ops.string_set(pipeline_lifecycle(), lc.data.to_json())

        config = GlobalConfig()
        _seed_odds(redis_ops, market_id)
        agent = ExecutorAgent(config, redis_client)
        agent._clob_adapter = PaperClobAdapter()
        agent._market_ids = [market_id]
        agent._initialize()
        agent.run_cycle()   # entry cycle
        agent.run_cycle()   # settlement cycle

        # Should have settled a trade
        keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(keys) >= 1

    def test_executor_skips_in_transitioning_state(self, redis_client, redis_ops):
        """Executor skips when lifecycle is in 'transitioning' state."""
        market_id = "btc-up-5min-001"
        _setup_trading_state(redis_ops, market_id)

        # Set lifecycle to transitioning
        lifecycle_data = json.dumps({
            "state": "transitioning",
            "current_market_id": market_id,
            "resolution_time": time.time() + 10,
        })
        redis_ops.string_set(pipeline_lifecycle(), lifecycle_data)

        config = GlobalConfig()
        agent = ExecutorAgent(config, redis_client)
        agent._clob_adapter = PaperClobAdapter()
        agent._market_ids = [market_id]
        agent._initialize()
        agent.run_cycle()

        # Should NOT have placed a trade
        keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(keys) == 0

    def test_executor_skips_in_waiting_state(self, redis_client, redis_ops):
        """Executor skips when lifecycle is in 'waiting' state."""
        market_id = "btc-up-5min-001"
        _setup_trading_state(redis_ops, market_id)

        lifecycle_data = json.dumps({"state": "waiting"})
        redis_ops.string_set(pipeline_lifecycle(), lifecycle_data)

        config = GlobalConfig()
        agent = ExecutorAgent(config, redis_client)
        agent._clob_adapter = PaperClobAdapter()
        agent._market_ids = [market_id]
        agent._initialize()
        agent.run_cycle()

        keys = redis_ops.keys_scan("trade:log:*", count=100)
        assert len(keys) == 0

    def test_lifecycle_full_cycle(self):
        """Test complete lifecycle: trading → transitioning → waiting."""
        lc = MarketLifecycle()

        # Start trading
        resolution = time.time() + 25  # 25s from now
        lc.activate_market("m1", resolution)
        assert lc.state == LifecycleState.TRADING

        # Tick should transition (T-25s < T-30s)
        lc.tick()
        assert lc.state == LifecycleState.TRANSITIONING

        # Manually set resolution to past
        lc._data.resolution_time = time.time() - 1
        lc.tick()
        assert lc.state == LifecycleState.WAITING
