"""Unit tests for POST /api/hl/reset-halt.

The endpoint clears the HL kill switch + circuit breaker state in Redis so
operators can recover from a halted state from the dashboard, mirroring
``scripts/reset_hl_trading_halt.py``.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dashboard_api.deps import get_redis_ops
from dashboard_api.main import app
from redis_layer.operations import RedisOperations


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _seed_halted_state(ops: RedisOperations) -> None:
    ops.string_set("hl:kill_switch", "1")
    ops.string_set("hl:kill_switch:reason", "circuit_breaker_tripped")
    ops.hash_set(
        "hl:circuit_breaker:state",
        {
            "tripped_at": str(time.time()),
            "trip_reason": "consecutive_rejects",
            "consecutive_rejects": "5",
            "slippage_history": "[]",
            "ws_disconnect_times": "[]",
        },
    )


def test_reset_halt_clears_kill_switch_and_circuit_breaker(redis_ops):
    _seed_halted_state(redis_ops)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    client = TestClient(app)
    response = client.post("/api/hl/reset-halt")

    assert response.status_code == 200
    assert response.json() == {"ok": True, "reason": None}
    assert redis_ops.string_get("hl:kill_switch") == "0"
    assert redis_ops.string_get("hl:kill_switch:reason") is None
    cb_state = redis_ops.hash_get("hl:circuit_breaker:state")
    assert cb_state["tripped_at"] == ""
    assert cb_state["trip_reason"] == ""
    assert cb_state["consecutive_rejects"] == "0"
    assert cb_state["slippage_history"] == "[]"
    assert cb_state["ws_disconnect_times"] == "[]"


def test_fix_reset_halt_clears_session_drawdown_pause(redis_ops):
    """Regression: the session-drawdown auto-pause (hl:executor:paused) and its
    baseline must be cleared by reset-halt. They live on different keys than the
    kill switch, so the pre-fix route left the "Session paused (drawdown limit)"
    banner lit forever (until 00:00 UTC). Baseline is dropped too so the next
    fill re-baselines at current equity instead of immediately re-pausing.
    """
    _seed_halted_state(redis_ops)
    redis_ops.string_set("hl:executor:paused", "1")
    redis_ops.string_set("hl:executor:session_baseline", "2026-06-19|9875.0")
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    client = TestClient(app)
    response = client.post("/api/hl/reset-halt")

    assert response.status_code == 200
    assert redis_ops.string_get("hl:executor:paused") is None
    assert redis_ops.string_get("hl:executor:session_baseline") is None


def test_reset_halt_sets_reset_request_marker(redis_ops):
    """A Redis-only DEL of hl:executor:paused re-arms within ~1s from the live
    engine's in-memory baseline. Reset-halt drops a reset-request marker the
    executor consumes to clear its in-memory baseline, so the pause truly releases.
    """
    _seed_halted_state(redis_ops)
    redis_ops.string_set("hl:executor:paused", "1")
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    client = TestClient(app)
    response = client.post("/api/hl/reset-halt")

    assert response.status_code == 200
    assert redis_ops.string_get("hl:executor:reset_request") == "1"


def test_reset_halt_is_idempotent(redis_ops):
    _seed_halted_state(redis_ops)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    client = TestClient(app)
    first = client.post("/api/hl/reset-halt")
    second = client.post("/api/hl/reset-halt")

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json() == {"ok": True, "reason": None}
    assert redis_ops.string_get("hl:kill_switch") == "0"


def test_reset_halt_works_when_state_was_clean(redis_ops):
    redis_ops.string_set("hl:kill_switch", "0")
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    client = TestClient(app)
    response = client.post("/api/hl/reset-halt")

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert redis_ops.string_get("hl:kill_switch") == "0"


def test_reset_halt_returns_500_when_redis_ops_unavailable():
    app.dependency_overrides[get_redis_ops] = lambda: None

    client = TestClient(app)
    response = client.post("/api/hl/reset-halt")

    assert response.status_code == 500
    body = response.json()
    assert body == {"ok": False, "reason": "redis_unavailable"}


def test_reset_halt_returns_500_when_kill_switch_raises(redis_ops, monkeypatch):
    _seed_halted_state(redis_ops)
    app.dependency_overrides[get_redis_ops] = lambda: redis_ops

    def _explode(self: Any) -> None:
        raise RuntimeError("redis exploded")

    monkeypatch.setattr(
        "risk.hl_kill_switch.HLKillSwitch.deactivate",
        _explode,
    )

    client = TestClient(app)
    response = client.post("/api/hl/reset-halt")

    assert response.status_code == 500
    body = response.json()
    assert body["ok"] is False
    assert "redis exploded" in body["reason"]
