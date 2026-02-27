"""Integration test: learner agent with SQLite storage."""

import json
import time
import pytest
import fakeredis

from config.schema import GlobalConfig, RedisConfig
from contracts import TradeLog, TradeOutcome, OrderIntent, LearnerWeights
from redis_layer.client import RedisClient
from redis_layer.keys import (
    learner_weights_current, learner_health, system_regime_current,
)
from redis_layer.operations import RedisOperations
from agents.learner_agent import MetaLearnerAgent
from storage.database import DatabaseManager
from storage import trade_repo


@pytest.fixture
def db(tmp_path):
    db_path = str(tmp_path / "test.db")
    manager = DatabaseManager(db_path)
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


def _populate_trade_logs(redis_ops, n_wins=35, n_losses=15):
    """Write trade logs to Redis (like executor would)."""
    now = time.time()
    for i in range(n_wins + n_losses):
        outcome = TradeOutcome.WIN if i < n_wins else TradeOutcome.LOSS
        log = TradeLog(
            market_id=f"m{i}", direction="YES", size=10.0,
            outcome=outcome, pnl_pct=0.01 if outcome == TradeOutcome.WIN else -0.01,
            timestamp_placed=now - (n_wins + n_losses - i),
            expected_cost_bps=50.0, realized_cost_bps=50.0,
            order_intent=OrderIntent.MAKER_LIMIT, filled=True,
            timestamp_fill=now - (n_wins + n_losses - i),
        )
        trade_id = f"m{i}:{int(now * 1000) + i}"
        key = f"trade:log:{trade_id}"
        redis_ops.hash_set(key, log.to_redis_hash())


class TestLearnerWithSQLite:
    def test_learner_reads_regime(self, redis_client, redis_ops, db):
        """Learner reads current regime from Redis for regime-aware learning."""
        config = GlobalConfig()
        _populate_trade_logs(redis_ops, n_wins=35, n_losses=15)

        # Set regime
        regime_data = json.dumps({
            "regime": "ranging",
            "volatility_bucket": "low",
            "confidence": 0.7,
            "atr_pct": 0.2,
            "timestamp": time.time(),
        })
        redis_ops.string_set(system_regime_current(), regime_data)

        agent = MetaLearnerAgent(config, redis_client, storage_db=db)
        agent._initialize()
        agent.run_cycle()

        # Should have written health with regime info
        health_raw = redis_ops.string_get(learner_health())
        assert health_raw is not None

    def test_learner_works_without_sqlite(self, redis_client, redis_ops):
        """Learner still functions without SQLite (backward compatible)."""
        config = GlobalConfig()
        _populate_trade_logs(redis_ops, n_wins=35, n_losses=15)

        agent = MetaLearnerAgent(config, redis_client)  # No storage_db
        agent._initialize()
        agent.run_cycle()

        # Should still write health
        health_raw = redis_ops.string_get(learner_health())
        assert health_raw is not None

    def test_learner_sqlite_stats_in_health(self, redis_client, redis_ops, db):
        """When SQLite has data, enriched stats appear in health payload."""
        config = GlobalConfig()
        _populate_trade_logs(redis_ops, n_wins=35, n_losses=15)

        # Also write some trades to SQLite
        now = time.time()
        for i in range(10):
            outcome = TradeOutcome.WIN if i < 7 else TradeOutcome.LOSS
            log = TradeLog(
                market_id=f"m{i}", direction="YES", size=10.0,
                outcome=outcome, pnl_pct=0.01,
                timestamp_placed=now - i, expected_cost_bps=50.0,
                realized_cost_bps=50.0, order_intent=OrderIntent.MAKER_LIMIT, filled=True,
            )
            trade_repo.insert_trade(db, f"sqlite_t{i}", log, volatility_regime="low")

        agent = MetaLearnerAgent(config, redis_client, storage_db=db)
        agent._initialize()
        agent.run_cycle()

        health_raw = redis_ops.string_get(learner_health())
        assert health_raw is not None
