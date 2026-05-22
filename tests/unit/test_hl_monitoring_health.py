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
