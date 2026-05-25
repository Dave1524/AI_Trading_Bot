"""Regression tests for HealthChecker — HL-PR-16 fix (Bug 2).

Bug: check() computes ws_connected in memory but never writes hl:ws:connected to Redis.
"""
from __future__ import annotations

from unittest.mock import MagicMock

from monitoring.health import HealthChecker
from risk.hl_kill_switch import HLKillSwitch


def test_fix_check_writes_ws_connected_key(redis_ops):
    """check() must persist ws_connected state to Redis key hl:ws:connected."""
    ws_client = MagicMock()
    ws_client.get_stats.return_value = {"subscription_count": 2, "disconnect_count": 0}
    kill_switch = HLKillSwitch(redis_ops)

    checker = HealthChecker(ws_client, redis_ops, kill_switch)
    checker.check()

    val = redis_ops.string_get("hl:ws:connected")
    assert val in ("0", "1"), f"hl:ws:connected not written to Redis; got {val!r}"


def test_fix_check_writes_zero_when_disconnected(redis_ops):
    """check() must write '0' to hl:ws:connected when WS has no subscriptions."""
    ws_client = MagicMock()
    ws_client.get_stats.return_value = {"subscription_count": 0, "disconnect_count": 1}
    kill_switch = HLKillSwitch(redis_ops)

    checker = HealthChecker(ws_client, redis_ops, kill_switch)
    result = checker.check()

    assert result["ws_connected"] is False
    assert redis_ops.string_get("hl:ws:connected") == "0"


def test_fix_check_writes_one_when_connected(redis_ops):
    """check() must write '1' to hl:ws:connected when WS has active subscriptions."""
    ws_client = MagicMock()
    ws_client.get_stats.return_value = {"subscription_count": 3, "disconnect_count": 0}
    kill_switch = HLKillSwitch(redis_ops)

    checker = HealthChecker(ws_client, redis_ops, kill_switch)
    result = checker.check()

    assert result["ws_connected"] is True
    assert redis_ops.string_get("hl:ws:connected") == "1"


# ── Regression: data-staleness halt gate (CLAUDE.md: stale >30s → halt) ─────


def _make_checker_with_ks(redis_ops) -> tuple["HealthChecker", "HLKillSwitch"]:
    from monitoring.health import HealthChecker as _HC
    from risk.hl_kill_switch import HLKillSwitch as _KS

    ws = MagicMock()
    ws.get_stats.return_value = {"subscription_count": 1, "disconnect_count": 0}
    ks = _KS(redis_ops)
    return _HC(ws, redis_ops, ks), ks


def test_fix_check_and_halt_if_stale_activates_on_stale_flag(redis_ops):
    """system:data_stale=1 → kill switch activates with reason 'data_stale'."""
    from redis_layer.keys import system_data_stale

    checker, ks = _make_checker_with_ks(redis_ops)
    redis_ops.string_set(system_data_stale(), "1")

    checker.check_and_halt_if_stale()

    assert ks.is_active()
    assert ks.get_reason() == "data_stale"


def test_fix_check_and_halt_if_stale_activates_on_old_event(redis_ops):
    """last_event_age_sec > max_event_age_sec → kill switch activates."""
    import time
    from redis_layer.keys import system_data_stale

    checker, ks = _make_checker_with_ks(redis_ops)
    redis_ops.string_set(system_data_stale(), "0")
    checker._last_event_ts = time.time() - 120  # 2 min ago

    checker.check_and_halt_if_stale(max_event_age_sec=30.0)

    assert ks.is_active()


def test_fix_check_and_halt_if_stale_noop_when_healthy(redis_ops):
    """Fresh data + recent events → kill switch stays inactive."""
    from redis_layer.keys import system_data_stale

    checker, ks = _make_checker_with_ks(redis_ops)
    redis_ops.string_set(system_data_stale(), "0")

    checker.check_and_halt_if_stale(max_event_age_sec=30.0)

    assert not ks.is_active()
