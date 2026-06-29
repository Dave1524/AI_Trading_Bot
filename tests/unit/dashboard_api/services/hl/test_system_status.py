"""Tests for dashboard_api.services.hl.status — system status + halt gating."""

from __future__ import annotations

import json
import time

import pytest

from dashboard_api.services.hl.status import (
    HL_FEATURE_STALE_MS,
    build_system_status,
    derive_risk_utilization,
    feed_stale,
    is_halted,
    latest_feature_snapshot,
    load_monitoring_metrics,
)


def _fresh_snapshot(now_ms: int) -> dict:
    return {"symbol": "BTC", "mark_px": 65000.0, "updated_ts_ms": now_ms - 5_000}


class TestLatestFeatureSnapshot:
    def test_returns_empty_on_none_ops(self) -> None:
        assert latest_feature_snapshot(None, "BTC") == {}

    def test_reads_feature_key_from_redis(self, redis_ops) -> None:
        now = int(time.time() * 1000)
        payload = {"symbol": "BTC", "mark_px": 65000.0, "updated_ts_ms": now}
        redis_ops.string_set("hl:features:BTC:latest", json.dumps(payload))
        snap = latest_feature_snapshot(redis_ops, "BTC")
        assert snap["mark_px"] == 65000.0

    def test_returns_empty_on_missing_key(self, redis_ops) -> None:
        assert latest_feature_snapshot(redis_ops, "MISSING") == {}


class TestFeedStale:
    def test_stale_when_snapshot_empty(self) -> None:
        assert feed_stale({}, int(time.time() * 1000)) is True

    def test_not_stale_when_recent(self) -> None:
        now_ms = int(time.time() * 1000)
        snap = {"updated_ts_ms": now_ms - 10_000}
        assert feed_stale(snap, now_ms) is False

    def test_stale_when_old(self) -> None:
        now_ms = int(time.time() * 1000)
        snap = {"updated_ts_ms": now_ms - HL_FEATURE_STALE_MS - 1}
        assert feed_stale(snap, now_ms) is True


class TestDeriveRiskUtilization:
    def test_none_when_no_activity(self) -> None:
        assert derive_risk_utilization({}) is None
        assert derive_risk_utilization({"fills_total": "0", "rejects_total": "0"}) is None

    def test_correct_pct(self) -> None:
        util = derive_risk_utilization({"fills_total": "3", "rejects_total": "1"})
        assert util == pytest.approx(25.0)

    def test_capped_at_100(self) -> None:
        util = derive_risk_utilization({"fills_total": "0", "rejects_total": "10"})
        assert util == pytest.approx(100.0)


class TestLoadMonitoringMetrics:
    def test_returns_empty_on_none_ops(self) -> None:
        assert load_monitoring_metrics(None) == {}

    def test_reads_metrics_hash(self, redis_ops) -> None:
        redis_ops.hash_set("hl:monitoring:metrics", {"signals_total": "5", "fills_total": "2"})
        metrics = load_monitoring_metrics(redis_ops)
        assert metrics["signals_total"] == "5"


class TestIsHalted:
    def test_halted_when_feed_stale(self) -> None:
        now_ms = int(time.time() * 1000)
        old_snap = {"updated_ts_ms": now_ms - HL_FEATURE_STALE_MS - 1}
        assert is_halted(None, old_snap, now_ms) is True

    def test_halted_when_kill_switch_set(self, redis_ops) -> None:
        now_ms = int(time.time() * 1000)
        fresh_snap = _fresh_snapshot(now_ms)
        redis_ops.string_set("hl:kill_switch", "1")
        assert is_halted(redis_ops, fresh_snap, now_ms) is True

    def test_not_halted_when_active(self, redis_ops) -> None:
        now_ms = int(time.time() * 1000)
        fresh_snap = _fresh_snapshot(now_ms)
        redis_ops.string_set("hl:kill_switch", "0")
        assert is_halted(redis_ops, fresh_snap, now_ms) is False


class TestBuildSystemStatus:
    def test_returns_active_when_all_healthy(self, redis_ops) -> None:
        now_ms = int(time.time() * 1000)
        redis_ops.string_set("system:data_stale", "0")
        redis_ops.string_set("hl:kill_switch", "0")
        redis_ops.hash_set("hl:monitoring:metrics", {"signals_total": "3", "fills_total": "1", "rejects_total": "0"})
        snap = _fresh_snapshot(now_ms)
        result = build_system_status(redis_ops, snap, now_ms)
        assert result.automationStatus == "active"
        assert result.halted is False

    def test_returns_halted_when_kill_switch(self, redis_ops) -> None:
        now_ms = int(time.time() * 1000)
        redis_ops.string_set("hl:kill_switch", "1")
        redis_ops.string_set("hl:kill_switch:reason", "circuit_breaker_tripped")
        snap = _fresh_snapshot(now_ms)
        result = build_system_status(redis_ops, snap, now_ms)
        assert result.automationStatus == "halted"
        assert result.halted is True
        assert result.killSwitchActive is True

    def test_warning_includes_circuit_breaker_reason(self, redis_ops) -> None:
        now_ms = int(time.time() * 1000)
        redis_ops.string_set("hl:kill_switch", "1")
        redis_ops.string_set("hl:kill_switch:reason", "circuit_breaker_tripped")
        redis_ops.hash_set(
            "hl:circuit_breaker:state",
            {"tripped_at": str(time.time()), "trip_reason": "consecutive_rejects"},
        )
        snap = _fresh_snapshot(now_ms)
        result = build_system_status(redis_ops, snap, now_ms)
        assert result.warning is not None
        assert "consecutive_rejects" in result.warning

    def test_poly_data_stale_does_not_halt_hl(self, redis_ops) -> None:
        now_ms = int(time.time() * 1000)
        redis_ops.string_set("system:data_stale", "1")  # Polymarket stale
        redis_ops.string_set("hl:kill_switch", "0")
        snap = _fresh_snapshot(now_ms)
        result = build_system_status(redis_ops, snap, now_ms)
        assert result.automationStatus == "active"
        assert result.polyDataStale is True
        assert result.hlFeedStale is False
