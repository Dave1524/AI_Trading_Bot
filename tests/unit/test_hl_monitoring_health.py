"""Regression tests for HealthChecker — HL-PR-16 fix (Bug 2).

Bug: check() computes ws_connected in memory but never writes hl:ws:connected to Redis.
"""
from __future__ import annotations

import fakeredis
import pytest
from unittest.mock import MagicMock

from config.schema import RedisConfig
from monitoring.health import HealthChecker
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from risk.hl_kill_switch import HLKillSwitch


def _make_redis_ops() -> RedisOperations:
    fake_server = fakeredis.FakeServer()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
    rc._connected = True
    return RedisOperations(rc)


def test_fix_check_writes_ws_connected_key():
    """check() must persist ws_connected state to Redis key hl:ws:connected."""
    redis_ops = _make_redis_ops()
    ws_client = MagicMock()
    ws_client.get_stats.return_value = {"subscription_count": 2, "disconnect_count": 0}
    kill_switch = HLKillSwitch(redis_ops)

    checker = HealthChecker(ws_client, redis_ops, kill_switch)
    checker.check()

    val = redis_ops.string_get("hl:ws:connected")
    assert val in ("0", "1"), f"hl:ws:connected not written to Redis; got {val!r}"


def test_fix_check_writes_zero_when_disconnected():
    """check() must write '0' to hl:ws:connected when WS has no subscriptions."""
    redis_ops = _make_redis_ops()
    ws_client = MagicMock()
    ws_client.get_stats.return_value = {"subscription_count": 0, "disconnect_count": 1}
    kill_switch = HLKillSwitch(redis_ops)

    checker = HealthChecker(ws_client, redis_ops, kill_switch)
    result = checker.check()

    assert result["ws_connected"] is False
    assert redis_ops.string_get("hl:ws:connected") == "0"


def test_fix_check_writes_one_when_connected():
    """check() must write '1' to hl:ws:connected when WS has active subscriptions."""
    redis_ops = _make_redis_ops()
    ws_client = MagicMock()
    ws_client.get_stats.return_value = {"subscription_count": 3, "disconnect_count": 0}
    kill_switch = HLKillSwitch(redis_ops)

    checker = HealthChecker(ws_client, redis_ops, kill_switch)
    result = checker.check()

    assert result["ws_connected"] is True
    assert redis_ops.string_get("hl:ws:connected") == "1"
