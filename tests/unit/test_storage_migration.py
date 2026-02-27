"""Unit tests for storage.migration — Redis to SQLite migration."""

import pytest
import fakeredis

from contracts import TradeLog, TradeOutcome, OrderIntent
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from redis_layer.keys import trade_log as trade_log_key
from storage.database import DatabaseManager
from storage.migration import migrate_redis_trades_to_sqlite
from storage import trade_repo


@pytest.fixture
def db(tmp_path):
    db_path = str(tmp_path / "test.db")
    manager = DatabaseManager(db_path)
    manager.initialize()
    return manager


@pytest.fixture
def redis_ops():
    server = fakeredis.FakeServer()
    config = type("C", (), {"host": "localhost", "port": 6379, "db": 0, "password": None,
                             "socket_timeout": 5, "socket_connect_timeout": 5,
                             "retry_on_timeout": True, "max_connections": 10})()
    client = RedisClient(config)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


def _write_trade(redis_ops, trade_id, outcome=TradeOutcome.WIN):
    log = TradeLog(
        market_id="market_abc", direction="YES", size=10.0,
        outcome=outcome, pnl_pct=0.02,
        timestamp_placed=1700000000.0, expected_cost_bps=50.0,
        realized_cost_bps=45.0, order_intent=OrderIntent.MAKER_LIMIT,
        filled=True, timestamp_fill=1700000005.0,
    )
    key = trade_log_key(trade_id)
    redis_ops.hash_set(key, log.to_redis_hash())


class TestMigration:
    def test_migrate_trades(self, db, redis_ops):
        _write_trade(redis_ops, "t1")
        _write_trade(redis_ops, "t2", TradeOutcome.LOSS)

        count = migrate_redis_trades_to_sqlite(redis_ops, db)
        assert count == 2
        assert trade_repo.get_trade_count(db) == 2

    def test_idempotent(self, db, redis_ops):
        _write_trade(redis_ops, "t1")

        migrate_redis_trades_to_sqlite(redis_ops, db)
        migrate_redis_trades_to_sqlite(redis_ops, db)  # Should not duplicate
        assert trade_repo.get_trade_count(db) == 1

    def test_dry_run(self, db, redis_ops):
        _write_trade(redis_ops, "t1")

        count = migrate_redis_trades_to_sqlite(redis_ops, db, dry_run=True)
        assert count == 1
        assert trade_repo.get_trade_count(db) == 0

    def test_empty_redis(self, db, redis_ops):
        count = migrate_redis_trades_to_sqlite(redis_ops, db)
        assert count == 0
