"""Integration tests for /api/debug/trades (PR-O)."""

import time
from unittest.mock import patch

import fakeredis
from fastapi.testclient import TestClient

from config.schema import RedisConfig
from dashboard_api.main import app
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


def _make_ops(fake_server) -> RedisOperations:
    """Build a RedisOperations backed by fakeredis for dashboard_api.routes.trade_log."""
    cfg = RedisConfig()
    client = RedisClient(cfg)
    client._client = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


def test_debug_trades_returns_smoke_entry(fake_redis_server):
    ops = _make_ops(fake_redis_server)

    # Write a synthetic smoke-test entry directly to Redis
    trade_id = "smoke_test_market:123"
    key = f"trade:log:{trade_id}"
    now = time.time()
    ops.hash_set(
        key,
        {
            "trade_id": trade_id,
            "market_id": "smoke_test_market",
            "direction": "YES",
            "outcome": "win",
            "setup_id": "smoke_test",
            "is_smoke_test": "true",
            "timestamp_placed": str(now),
        },
    )

    with patch("dashboard_api.routes.trade_log._get_redis_ops", return_value=ops):
        client = TestClient(app)
        resp = client.get("/api/debug/trades")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] >= 1
    assert data["source"] == "redis"
    assert data["trades"][0]["is_smoke_test"] == "true"


def test_debug_trades_empty_when_no_keys(fake_redis_server):
    ops = _make_ops(fake_redis_server)
    # best-effort cleanup of any existing smoke keys for this test
    keys = ops.keys_scan("trade:log:smoke_test_market:*", count=10_000, page_size=500)
    for k in keys:
        ops.delete(k)

    with patch("dashboard_api.routes.trade_log._get_redis_ops", return_value=ops):
        client = TestClient(app)
        resp = client.get("/api/debug/trades")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0
    assert data["trades"] == []


def test_debug_trades_limit_param(fake_redis_server):
    ops = _make_ops(fake_redis_server)
    # Clear any existing keys, then write 25 entries
    keys = ops.keys_scan("trade:log:test_limit_*", count=10_000, page_size=500)
    for k in keys:
        ops.delete(k)

    base_ts = time.time()
    for i in range(25):
        trade_id = f"test_limit_{i}"
        key = f"trade:log:{trade_id}"
        ops.hash_set(
            key,
            {
                "trade_id": trade_id,
                "market_id": "mkt",
                "direction": "YES",
                "outcome": "win",
                "timestamp_placed": str(base_ts + i),
            },
        )

    with patch("dashboard_api.routes.trade_log._get_redis_ops", return_value=ops):
        client = TestClient(app)
        resp = client.get("/api/debug/trades?limit=5")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["trades"]) <= 5

