"""Integration tests for GET /api/pending-positions and GET /api/debug/trades with pending (PR-P)."""

import time
from unittest.mock import patch

import fakeredis
from fastapi.testclient import TestClient

from config.schema import RedisConfig
from dashboard_api.main import app
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


def _make_ops(fake_server) -> RedisOperations:
    cfg = RedisConfig()
    client = RedisClient(cfg)
    client._client = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


def test_pending_positions_returns_entry(fake_redis_server):
    ops = _make_ops(fake_redis_server)
    ops.hash_set(
        "trade:pending:mkt1",
        {
            "trade_id": "mkt1:123",
            "market_id": "mkt1",
            "direction": "YES",
            "size": "10.0",
            "entry_odds": "0.55",
            "entry_time": str(time.time()),
            "setup_id": "wyckoff_spring",
            "order_intent": "MAKER_LIMIT",
            "status": "open",
        },
    )

    with patch("dashboard_api.routes.trade_log._get_redis_ops", return_value=ops):
        client = TestClient(app)
        resp = client.get("/api/pending-positions")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert len(data["positions"]) == 1
    assert data["positions"][0]["status"] == "open"
    assert data["positions"][0]["market_id"] == "mkt1"


def test_pending_positions_empty(fake_redis_server):
    ops = _make_ops(fake_redis_server)

    with patch("dashboard_api.routes.trade_log._get_redis_ops", return_value=ops):
        client = TestClient(app)
        resp = client.get("/api/pending-positions")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 0
    assert data["positions"] == []


def test_debug_trades_includes_pending(fake_redis_server):
    ops = _make_ops(fake_redis_server)
    now = time.time()
    ops.hash_set(
        "trade:log:mkt1:111",
        {
            "market_id": "mkt1",
            "direction": "YES",
            "outcome": "win",
            "timestamp_placed": str(now - 100),
        },
    )
    ops.hash_set(
        "trade:pending:mkt2",
        {
            "trade_id": "mkt2:222",
            "market_id": "mkt2",
            "direction": "NO",
            "entry_time": str(now),
            "status": "open",
        },
    )

    with patch("dashboard_api.routes.trade_log._get_redis_ops", return_value=ops):
        client = TestClient(app)
        resp = client.get("/api/debug/trades")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 2
    statuses = {t["status"] for t in data["trades"]}
    assert "closed" in statuses
    assert "open" in statuses
