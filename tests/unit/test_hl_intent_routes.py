"""Thin manual-intent endpoints (Phase 3 Slice C).

Each POST writes ONE entry to ``hl:manual_intent:{symbol}`` and returns a pending
handle; the executor (the single writer of position state) applies it and acks.
These routes must NOT touch ``manual_orders`` — the process-local fake book was
the mis-wired-Close root cause.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from dashboard_api.deps import get_hl_symbol_source, get_redis_ops
from dashboard_api.main import app
from redis_layer.keys import hl_manual_intent, hl_manual_intent_ack
from redis_layer.operations import RedisOperations


@pytest.fixture(autouse=True)
def _overrides(redis_ops):
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops
    app.dependency_overrides[get_hl_symbol_source] = lambda: ["BTC", "ETH"]
    yield
    app.dependency_overrides.clear()


def _entries(ops: RedisOperations, symbol: str = "BTC") -> list[tuple[str, dict]]:
    return ops.stream_range(hl_manual_intent(symbol), start="-", end="+")


def test_close_writes_close_intent_and_returns_handle(redis_ops):
    response = TestClient(app).post("/api/hl/positions/BTC/close")

    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "BTC"
    assert body["action"] == "close"
    assert body["status"] == "pending"
    entries = _entries(redis_ops)
    assert len(entries) == 1
    fields = entries[0][1]
    assert fields["action"] == "close"
    assert fields["intent_id"] == body["intentId"]
    assert int(fields["ts_ms"]) > 0


def test_close_partial_writes_pct(redis_ops):
    response = TestClient(app).post(
        "/api/hl/positions/BTC/close-partial", json={"pct": 0.5}
    )

    assert response.status_code == 200
    assert response.json()["action"] == "partial_close"
    fields = _entries(redis_ops)[0][1]
    assert fields["action"] == "partial_close"
    assert fields["pct"] == "0.5"


def test_close_partial_full_pct_becomes_close(redis_ops):
    response = TestClient(app).post(
        "/api/hl/positions/BTC/close-partial", json={"pct": 1.0}
    )

    assert response.status_code == 200
    assert response.json()["action"] == "close"
    assert _entries(redis_ops)[0][1]["action"] == "close"


@pytest.mark.parametrize("pct", [0.0, -0.5, 1.5])
def test_close_partial_invalid_pct_is_422(redis_ops, pct):
    response = TestClient(app).post(
        "/api/hl/positions/BTC/close-partial", json={"pct": pct}
    )
    assert response.status_code == 422
    assert _entries(redis_ops) == []


def test_stop_breakeven_intent(redis_ops):
    response = TestClient(app).post(
        "/api/hl/positions/BTC/stop", json={"breakeven": True}
    )

    assert response.status_code == 200
    assert response.json()["action"] == "stop_breakeven"
    assert _entries(redis_ops)[0][1]["action"] == "stop_breakeven"


def test_adjust_stop_intent_writes_px(redis_ops):
    response = TestClient(app).post(
        "/api/hl/positions/BTC/stop", json={"stopPx": 49_900.0}
    )

    assert response.status_code == 200
    assert response.json()["action"] == "adjust_stop"
    fields = _entries(redis_ops)[0][1]
    assert fields["action"] == "adjust_stop"
    assert fields["stop_px"] == "49900.0"


def test_stop_requires_breakeven_or_px(redis_ops):
    response = TestClient(app).post("/api/hl/positions/BTC/stop", json={})
    assert response.status_code == 422
    assert _entries(redis_ops) == []


def test_adjust_target_intent(redis_ops):
    response = TestClient(app).post(
        "/api/hl/positions/BTC/target", json={"targetPx": 51_000.0}
    )

    assert response.status_code == 200
    assert response.json()["action"] == "adjust_target"
    assert _entries(redis_ops)[0][1]["target_px"] == "51000.0"


def test_clear_target_intent(redis_ops):
    response = TestClient(app).post(
        "/api/hl/positions/BTC/target", json={"targetPx": 0}
    )
    assert response.status_code == 200
    assert _entries(redis_ops)[0][1]["target_px"] == "0.0"


def test_intent_ack_none_before_executor_processes(redis_ops):
    response = TestClient(app).get("/api/hl/positions/BTC/intent-ack")
    assert response.status_code == 200
    assert response.json()["status"] == "none"


def test_intent_ack_returns_executor_ack(redis_ops):
    redis_ops.hash_set(
        hl_manual_intent_ack("BTC"),
        {
            "intent_id": "i1", "action": "close", "status": "applied",
            "reason": "ok", "ts_ms": "1710000000000",
        },
    )

    response = TestClient(app).get("/api/hl/positions/BTC/intent-ack")

    assert response.status_code == 200
    body = response.json()
    assert body["intentId"] == "i1"
    assert body["action"] == "close"
    assert body["status"] == "applied"
    assert body["reason"] == "ok"
    assert body["tsMs"] == 1_710_000_000_000


def test_intent_routes_500_without_redis():
    app.dependency_overrides[get_redis_ops] = lambda: None
    response = TestClient(app).post("/api/hl/positions/BTC/close")
    assert response.status_code == 500
