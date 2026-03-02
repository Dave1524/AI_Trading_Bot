"""Unit tests for PR K observability API endpoints.

Tests: GET /api/risk/events, GET /api/signal/narrative/{market_id},
       GET /api/executor/metrics
"""

import json
from unittest.mock import patch

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from config.schema import RedisConfig
from dashboard_api.deps import get_redis_ops
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


def _make_ops(fake_server) -> RedisOperations:
    """Build a RedisOperations backed by fakeredis."""
    config = RedisConfig()
    client = RedisClient(config)
    client._client = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


# ── Risk Events ──────────────────────────────────────────────────────────────

@pytest.fixture
def risk_app(fake_redis_server):
    from dashboard_api.routes.risk import router
    app = FastAPI()
    app.include_router(router, prefix="/api")
    ops = _make_ops(fake_redis_server)
    app.dependency_overrides[get_redis_ops] = lambda: ops
    return app, ops


def test_risk_events_returns_events(risk_app):
    app, ops = risk_app
    ts = 1700000000.0
    member = json.dumps({"market_id": "mkt1", "reason": "stale", "portfolio_exposure_pct": 0.0})
    ops.sorted_set_add("risk:events", {member: ts})

    resp = TestClient(app).get("/api/risk/events")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert data["events"][0]["market_id"] == "mkt1"
    assert data["events"][0]["reason"] == "stale"
    assert data["events"][0]["ts"] == pytest.approx(ts)


def test_risk_events_empty_key_returns_empty(risk_app):
    app, _ = risk_app
    resp = TestClient(app).get("/api/risk/events")
    assert resp.status_code == 200
    assert resp.json() == {"events": [], "count": 0}


def test_risk_events_since_ts_filter(risk_app):
    app, ops = risk_app
    ts_old = 1700000000.0
    ts_new = 1700000100.0
    ops.sorted_set_add("risk:events", {
        json.dumps({"market_id": "old_mkt", "reason": "x", "portfolio_exposure_pct": 0.0}): ts_old,
        json.dumps({"market_id": "new_mkt", "reason": "y", "portfolio_exposure_pct": 0.0}): ts_new,
    })

    resp = TestClient(app).get(f"/api/risk/events?since_ts={ts_old + 1}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert data["events"][0]["market_id"] == "new_mkt"


def test_risk_events_limit_param(risk_app):
    app, ops = risk_app
    for i in range(5):
        member = json.dumps({"market_id": f"m{i}", "reason": "stale", "portfolio_exposure_pct": 0.0})
        ops.sorted_set_add("risk:events", {member: float(1700000000 + i)})

    resp = TestClient(app).get("/api/risk/events?limit=3")
    assert resp.status_code == 200
    assert resp.json()["count"] == 3


# ── Signal Narrative ─────────────────────────────────────────────────────────

def test_narrative_signal_returns_hash(fake_redis_server):
    fake_ops = _make_ops(fake_redis_server)
    fake_ops.hash_set("signal:narrative:mkt1", {
        "bias": "YES",
        "confidence": "0.72",
        "summary": "Bullish sentiment",
        "source": "llm",
        "market_id": "mkt1",
    })

    from dashboard_api.routes.signal import router
    app = FastAPI()
    app.include_router(router, prefix="/api")

    with patch("dashboard_api.routes.signal.get_redis_ops", return_value=fake_ops):
        resp = TestClient(app).get("/api/signal/narrative/mkt1")

    assert resp.status_code == 200
    data = resp.json()
    assert data["bias"] == "YES"
    assert data["confidence"] == pytest.approx(0.72)
    assert data["summary"] == "Bullish sentiment"


def test_narrative_signal_missing_returns_404(fake_redis_server):
    fake_ops = _make_ops(fake_redis_server)

    from dashboard_api.routes.signal import router
    app = FastAPI()
    app.include_router(router, prefix="/api")

    with patch("dashboard_api.routes.signal.get_redis_ops", return_value=fake_ops):
        resp = TestClient(app).get("/api/signal/narrative/unknown_market")

    assert resp.status_code == 404


# ── Executor Metrics ─────────────────────────────────────────────────────────

@pytest.fixture
def executor_app(fake_redis_server):
    from dashboard_api.routes.executor_metrics import router
    app = FastAPI()
    app.include_router(router, prefix="/api")
    ops = _make_ops(fake_redis_server)
    app.dependency_overrides[get_redis_ops] = lambda: ops
    return app, ops


def test_executor_metrics_returns_computed(executor_app):
    app, ops = executor_app
    ops.hash_set("executor:metrics", {
        "fill_count": "8",
        "reject_count": "2",
        "slippage_sum_bps": "40.0",
        "retry_count": "1",
        "last_updated_ts": "1700000000.0",
    })

    resp = TestClient(app).get("/api/executor/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["fill_count"] == 8
    assert data["reject_count"] == 2
    assert data["fill_rate"] == pytest.approx(0.8)
    assert data["slippage_avg_bps"] == pytest.approx(5.0)
    assert data["retry_count"] == 1
    assert data["last_updated_ts"] == pytest.approx(1700000000.0)


def test_executor_metrics_empty_key_returns_zeros(executor_app):
    app, _ = executor_app
    resp = TestClient(app).get("/api/executor/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["fill_count"] == 0
    assert data["reject_count"] == 0
    assert data["fill_rate"] == pytest.approx(0.0)
    assert data["slippage_avg_bps"] == pytest.approx(0.0)
    assert data["retry_count"] == 0
    assert data["last_updated_ts"] is None
