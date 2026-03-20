"""Unit tests for SystemClock — HL-PR-11."""

import threading
import time

import pytest
import fakeredis

from config.schema import RedisConfig
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations

from domain.clock import SystemClock


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_redis_ops() -> RedisOperations:
    server = fakeredis.FakeServer()
    config = RedisConfig()
    client = RedisClient(config)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


# ---------------------------------------------------------------------------
# now_ms
# ---------------------------------------------------------------------------

def test_now_ms_returns_int():
    clock = SystemClock()
    ts = clock.now_ms()
    assert isinstance(ts, int)


def test_now_ms_plausible_range():
    clock = SystemClock()
    ts = clock.now_ms()
    now = int(time.time() * 1000)
    assert ts > 1_700_000_000_000
    assert ts < now + 1000


# ---------------------------------------------------------------------------
# update_from_exchange / exchange_offset_ms
# ---------------------------------------------------------------------------

def test_offset_converges_toward_200():
    """Feed exchange_ts = now - 200 twenty times; offset should converge near +200."""
    clock = SystemClock()
    for _ in range(20):
        local_ms = clock.now_ms()
        clock.update_from_exchange(local_ms - 200)
    offset = clock.exchange_offset_ms()
    assert abs(offset - 200) < 50, f"Expected offset ~200 but got {offset}"


def test_offset_is_int():
    clock = SystemClock()
    clock.update_from_exchange(clock.now_ms() - 100)
    assert isinstance(clock.exchange_offset_ms(), int)


# ---------------------------------------------------------------------------
# skew_ok
# ---------------------------------------------------------------------------

def test_skew_ok_false_when_offset_large():
    """Offset ~600 ms → skew_ok(500) must return False."""
    clock = SystemClock()
    for _ in range(30):
        clock.update_from_exchange(clock.now_ms() - 600)
    assert clock.skew_ok(threshold_ms=500) is False


def test_skew_ok_true_when_offset_small():
    """Offset ~200 ms → skew_ok(500) must return True."""
    clock = SystemClock()
    for _ in range(30):
        clock.update_from_exchange(clock.now_ms() - 200)
    assert clock.skew_ok(threshold_ms=500) is True


def test_skew_ok_sets_data_stale_on_false():
    """When skew_ok returns False, data_stale key must be '1'."""
    ops = _make_redis_ops()
    clock = SystemClock(redis_ops=ops)
    for _ in range(30):
        clock.update_from_exchange(clock.now_ms() - 600)
    result = clock.skew_ok(threshold_ms=500)
    assert result is False
    assert ops.string_get("system:data_stale") == "1"


def test_skew_ok_does_not_set_data_stale_on_true():
    """When skew_ok returns True, data_stale key must NOT be '1'."""
    ops = _make_redis_ops()
    clock = SystemClock(redis_ops=ops)
    for _ in range(30):
        clock.update_from_exchange(clock.now_ms() - 200)
    result = clock.skew_ok(threshold_ms=500)
    assert result is True
    val = ops.string_get("system:data_stale")
    assert val != "1"


def test_fix_trading_halted_data_stale_skew_recovery_clears_redis():
    """After skew trips system:data_stale=1, recovery must clear to 0 (armed-by-skew only)."""
    ops = _make_redis_ops()
    clock = SystemClock(redis_ops=ops)
    for _ in range(30):
        clock.update_from_exchange(clock.now_ms() - 600)
    assert clock.skew_ok(threshold_ms=500) is False
    assert ops.string_get("system:data_stale") == "1"
    for _ in range(30):
        clock.update_from_exchange(clock.now_ms() - 200)
    assert clock.skew_ok(threshold_ms=500) is True
    assert ops.string_get("system:data_stale") == "0"


def test_fix_trading_halted_data_stale_skew_does_not_clear_foreign_stale():
    """If another component set stale=1, skew_ok(True) must not overwrite without prior skew trip."""
    ops = _make_redis_ops()
    ops.string_set("system:data_stale", "1")
    clock = SystemClock(redis_ops=ops)
    for _ in range(30):
        clock.update_from_exchange(clock.now_ms() - 200)
    assert clock.skew_ok(threshold_ms=500) is True
    assert ops.string_get("system:data_stale") == "1"


# ---------------------------------------------------------------------------
# align
# ---------------------------------------------------------------------------

def test_align_adds_offset():
    clock = SystemClock()
    for _ in range(20):
        clock.update_from_exchange(clock.now_ms() - 200)
    ts = 1_700_000_000_000
    aligned = clock.align(ts)
    assert aligned == ts + clock.exchange_offset_ms()


def test_align_returns_int():
    clock = SystemClock()
    assert isinstance(clock.align(1_700_000_000_000), int)


# ---------------------------------------------------------------------------
# Thread safety
# ---------------------------------------------------------------------------

def test_thread_safety_no_exceptions():
    """10 threads × 100 updates must raise no exceptions."""
    clock = SystemClock()
    errors: list[Exception] = []

    def worker():
        try:
            for _ in range(100):
                clock.update_from_exchange(clock.now_ms() - 300)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"Thread safety errors: {errors}"
