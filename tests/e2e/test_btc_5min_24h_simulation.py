"""E2E: 1-hour simulated run (12 market cycles), verify full system.

Tests that the lifecycle state machine transitions correctly through
12 complete market cycles (5 min each = 1 hour simulated).
"""

import json
import time
import pytest
import fakeredis

from config.schema import GlobalConfig, RedisConfig
from redis_layer.client import RedisClient
from redis_layer.keys import (
    system_data_stale, signal_ta, risk_portfolio,
    learner_weights_current, pipeline_active_market_ids,
    pipeline_lifecycle, strategist_overrides, market_odds,
)
from redis_layer.operations import RedisOperations
from contracts import (
    StrategySignal, MarketState, InvalidationRules,
    OrderIntent, RiskPortfolioState, LearnerWeights, TradeOutcome,
)
from data_pipeline.market_lifecycle import MarketLifecycle, LifecycleState
from agents.executor_agent import ExecutorAgent
from executor import PaperClobAdapter
from storage.database import DatabaseManager
from storage import trade_repo


@pytest.fixture
def db(tmp_path):
    manager = DatabaseManager(str(tmp_path / "test.db"))
    manager.initialize()
    return manager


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


def _setup_market(redis_ops, market_id):
    """Set up Redis state for a single market."""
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
    redis_ops.hash_set(market_odds(market_id), {
        "best_bid": "0.66", "best_ask": "0.68",
        "mid": "0.67", "timestamp": str(time.time()),
    })


@pytest.mark.slow
class TestBtc5Min24hSimulation:
    def test_12_market_cycles(self, redis_client, redis_ops, db):
        """Simulate 12 complete market cycles (1 hour).

        Each cycle:
        1. Activate market → TRADING
        2. Executor places trade
        3. T-30s → TRANSITIONING (no new trades)
        4. T+0 → WAITING (market resolved)
        5. Activate next market
        """
        config = GlobalConfig()
        executor = ExecutorAgent(config, redis_client, storage_db=db)
        executor._clob_adapter = PaperClobAdapter()
        executor._initialize()

        lifecycle = MarketLifecycle()
        total_trades = 0

        for cycle in range(12):
            market_id = f"btc-up-5min-{cycle:04d}"
            _setup_market(redis_ops, market_id)

            # Phase 1: TRADING
            resolution_time = time.time() + 300  # 5 min
            lifecycle.activate_market(market_id, resolution_time)
            assert lifecycle.state == LifecycleState.TRADING

            # Write lifecycle to Redis
            redis_ops.string_set(pipeline_lifecycle(), lifecycle.data.to_json())

            # Executor entry + settlement (2-phase paper trading)
            executor._market_ids = [market_id]
            executor.run_cycle()   # entry cycle: opens position
            executor.run_cycle()   # settlement cycle: settles position, writes trade log

            # Count trades placed
            keys = redis_ops.keys_scan("trade:log:*", count=1000)
            new_total = len(keys)
            trades_this_cycle = new_total - total_trades
            total_trades = new_total

            # Should have placed at least 1 trade
            assert trades_this_cycle >= 1, f"Cycle {cycle}: no trade placed"

            # Phase 2: TRANSITIONING
            lifecycle._data.resolution_time = time.time() + 10  # Within T-30s
            lifecycle.tick()
            assert lifecycle.state == LifecycleState.TRANSITIONING
            redis_ops.string_set(pipeline_lifecycle(), lifecycle.data.to_json())

            # Executor should skip
            executor.run_cycle()
            assert len(redis_ops.keys_scan("trade:log:*", count=1000)) == total_trades

            # Phase 3: WAITING (resolution)
            lifecycle._data.resolution_time = time.time() - 1
            lifecycle.tick()
            assert lifecycle.state == LifecycleState.WAITING
            redis_ops.string_set(pipeline_lifecycle(), lifecycle.data.to_json())

        # Verify totals
        assert total_trades == 12, f"Expected 12 trades, got {total_trades}"

        # Verify SQLite has all trades
        sqlite_count = trade_repo.get_trade_count(db)
        assert sqlite_count == 12

    def test_lifecycle_serialization_survives_restart(self, redis_ops):
        """Lifecycle state can be persisted to Redis and restored."""
        lifecycle = MarketLifecycle()
        lifecycle.activate_market("m1", time.time() + 300)

        # Serialize to Redis
        redis_ops.string_set(pipeline_lifecycle(), lifecycle.data.to_json())

        # Simulate restart
        from data_pipeline.market_lifecycle import MarketLifecycleData
        raw = redis_ops.string_get(pipeline_lifecycle())
        restored_data = MarketLifecycleData.from_json(raw)

        new_lifecycle = MarketLifecycle()
        new_lifecycle.restore(restored_data)

        assert new_lifecycle.state == LifecycleState.TRADING
        assert new_lifecycle.current_market_id == "m1"
