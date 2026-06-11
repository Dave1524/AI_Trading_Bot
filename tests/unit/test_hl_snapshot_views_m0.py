"""M0 snapshot-fidelity read tests — paused, realized PnL, last-reject projection."""

from __future__ import annotations

import time

import pytest

from dashboard_api.services.hl import snapshot_views
from dashboard_api.services.hl.status import build_system_status
from redis_layer.operations import RedisOperations


_BASE_STATUS: dict = {
    "automationStatus": "active",
    "paperMode": True,
    "liveModeEnabled": False,
    "stale": False,
    "hlFeedStale": False,
    "polyDataStale": False,
    "halted": False,
    "paused": False,
    "warning": None,
    "killSwitchActive": False,
    "circuitBreaker": {"active": False, "reason": None, "consecutiveRejects": 0},
    "metrics": {"signalsTotal": 0, "fillsTotal": 0, "rejectsTotal": 0, "feedLatencyMs": None},
}

_NOW_MS = int(time.time() * 1000)


class TestAccountRealizedPnl:
    def test_defaults_to_zero(self) -> None:
        result = snapshot_views.account("BTC", None, _BASE_STATUS, [])
        assert result["realizedPnlUsd"] == 0.0

    def test_realized_pnl_passed_through(self) -> None:
        result = snapshot_views.account("BTC", None, _BASE_STATUS, [], realized_pnl=42.5)
        assert result["realizedPnlUsd"] == pytest.approx(42.5)

    def test_equity_includes_realized(self) -> None:
        result = snapshot_views.account("BTC", None, _BASE_STATUS, [], realized_pnl=100.0)
        assert result["equityUsd"] == pytest.approx(10_100.0)

    def test_equity_includes_unrealized_plus_realized(self) -> None:
        position = {"unrealizedPnlUsd": 50.0, "marginUsedUsd": 200.0}
        result = snapshot_views.account("BTC", position, _BASE_STATUS, [], realized_pnl=30.0)
        assert result["equityUsd"] == pytest.approx(10_080.0)

    def test_negative_realized_reduces_equity(self) -> None:
        result = snapshot_views.account("BTC", None, _BASE_STATUS, [], realized_pnl=-150.0)
        assert result["realizedPnlUsd"] == pytest.approx(-150.0)
        assert result["equityUsd"] == pytest.approx(9_850.0)


class TestSystemStatusPaused:
    def test_paused_false_when_no_redis(self) -> None:
        status = build_system_status(None, {}, now_ms=0)
        assert status.paused is False

    def test_paused_false_when_key_absent(self, redis_ops: RedisOperations) -> None:
        fresh_ts = int(time.time() * 1000)
        status = build_system_status(redis_ops, {"updated_ts_ms": fresh_ts}, now_ms=fresh_ts)
        assert status.paused is False

    def test_paused_true_when_key_is_one(self, redis_ops: RedisOperations) -> None:
        redis_ops.string_set("hl:executor:paused", "1")
        fresh_ts = int(time.time() * 1000)
        status = build_system_status(redis_ops, {"updated_ts_ms": fresh_ts}, now_ms=fresh_ts)
        assert status.paused is True

    def test_paused_false_when_key_is_zero(self, redis_ops: RedisOperations) -> None:
        redis_ops.string_set("hl:executor:paused", "0")
        fresh_ts = int(time.time() * 1000)
        status = build_system_status(redis_ops, {"updated_ts_ms": fresh_ts}, now_ms=fresh_ts)
        assert status.paused is False

    def test_paused_present_in_model_dump(self) -> None:
        status = build_system_status(None, {}, now_ms=0)
        assert "paused" in status.model_dump()
