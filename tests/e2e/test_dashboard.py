"""E2E: Dashboard API — health, metrics, trade log, positions (AC-02)."""

import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from dashboard_api.main import app
from redis_layer.keys import system_health
from tests.conftest import redis_client, redis_ops, default_config


@pytest.fixture
def client_with_redis(redis_client, redis_ops, default_config):
    """TestClient with Redis operations patched to use fakeredis."""
    def _get_ops():
        return redis_ops

    with (
        patch("dashboard_api.routes.health._get_redis_ops", side_effect=lambda: (redis_client, redis_ops)),
        patch("dashboard_api.routes.metrics._get_redis_ops", _get_ops),
        patch("dashboard_api.routes.trade_log._get_redis_ops", _get_ops),
        patch("dashboard_api.routes.positions._get_redis_ops", _get_ops),
        patch("dashboard_api.routes.learner._get_redis_ops", _get_ops),
        patch("dashboard_api.routes.risk_state._get_redis_ops", _get_ops),
    ):
        yield TestClient(app)


def test_health_returns_agents(client_with_redis, redis_ops):
    """GET /api/health returns redis ok and whichever agents are actually beating.

    The endpoint enumerates the ``system:health:*`` keys that exist rather than
    reporting a hardcoded roster — that change is what made it track-agnostic
    (an HL-only run used to show every HL agent as "disconnected"). So the test
    seeds the heartbeats it expects to see, and checks that an agent which is
    NOT beating is absent: asserting only on seeded names would pass against a
    hardcoded roster too.
    """
    redis_ops.string_set(system_health("data_pipeline"), "1700000000.0")
    redis_ops.string_set(system_health("executor"), "1700000001.0")

    r = client_with_redis.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["redis"] == "ok"
    assert data["agents"]["data_pipeline"] == {
        "connected": True,
        "last_seen": "1700000000.0",
    }
    assert data["agents"]["executor"]["connected"] is True
    assert "narrative" not in data["agents"]


def test_metrics_returns_shape(client_with_redis):
    """GET /api/metrics returns STRAT-005 metrics shape."""
    r = client_with_redis.get("/api/metrics")
    assert r.status_code == 200
    data = r.json()
    assert "metrics" in data
    m = data["metrics"]
    assert "win_rate" in m
    assert "profitability" in m
    assert "cost_per_trade" in m
    assert "learning_improvement" in m
    assert "reliability" in m
    assert "daily_trades" in m


def test_trade_log_returns_list(client_with_redis):
    """GET /api/trade-log returns trades array."""
    r = client_with_redis.get("/api/trade-log")
    assert r.status_code == 200
    data = r.json()
    assert "trades" in data
    assert "count" in data


def test_learner_returns_weights(client_with_redis):
    """GET /api/learner returns weights and health."""
    r = client_with_redis.get("/api/learner")
    assert r.status_code == 200
    data = r.json()
    assert "weights" in data
    assert "health" in data


def test_positions_returns_risk_state(client_with_redis):
    """GET /api/positions returns risk portfolio or positions."""
    r = client_with_redis.get("/api/positions")
    assert r.status_code == 200
    data = r.json()
    assert "positions" in data or "risk_portfolio" in data
