"""HLEngineLock singleton guard (dual-engine incident, 2026-06-12).

The Docker hl_engine container and a local run_hl.py consumed the same
hl:signals:* streams and double-executed every signal. A pgrep check cannot
see across the container boundary, so mutual exclusion lives in the shared
resource itself: hl:engine:lock (SET NX + TTL + heartbeat refresh), with
--steal-lock as the crashed-holder escape hatch.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from redis_layer.keys import hl_engine_lock
from venues.hyperliquid.engine_lock import EngineLockHeldError, HLEngineLock

LOCK_KEY = hl_engine_lock()


@pytest.fixture()
def redis_client() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis(decode_responses=True)


def test_lock_key_is_registered() -> None:
    from redis_layer.keys import KEY_REGISTRY

    assert LOCK_KEY == "hl:engine:lock"
    assert KEY_REGISTRY[LOCK_KEY] == "string"


def test_acquire_sets_lock_with_ttl_and_identity(redis_client) -> None:
    lock = HLEngineLock(redis_client, ttl_sec=30)

    lock.acquire()

    holder = json.loads(redis_client.get(LOCK_KEY))
    assert holder["pid"] == os.getpid()
    assert holder["hostname"]
    assert holder["started_at"]
    assert 0 < redis_client.ttl(LOCK_KEY) <= 30


def test_second_engine_is_refused_and_error_names_holder(redis_client) -> None:
    HLEngineLock(redis_client).acquire()
    second = HLEngineLock(redis_client)

    with pytest.raises(EngineLockHeldError) as exc_info:
        second.acquire()

    message = str(exc_info.value)
    assert str(os.getpid()) in message
    assert "--steal-lock" in message


def test_steal_takes_over_lock(redis_client) -> None:
    first = HLEngineLock(redis_client)
    first.acquire()
    second = HLEngineLock(redis_client)

    second.acquire(steal=True)

    assert second.refresh_if_owned() is True
    assert first.refresh_if_owned() is False


def test_acquire_succeeds_after_holder_lock_expired(redis_client) -> None:
    HLEngineLock(redis_client).acquire()
    redis_client.delete(LOCK_KEY)  # crash + TTL elapsed

    HLEngineLock(redis_client).acquire()

    assert redis_client.exists(LOCK_KEY)


def test_release_deletes_own_lock(redis_client) -> None:
    lock = HLEngineLock(redis_client)
    lock.acquire()

    lock.release()

    assert not redis_client.exists(LOCK_KEY)


def test_release_leaves_foreign_lock_alone(redis_client) -> None:
    first = HLEngineLock(redis_client)
    first.acquire()
    second = HLEngineLock(redis_client)
    second.acquire(steal=True)

    first.release()

    assert redis_client.exists(LOCK_KEY)
    assert second.refresh_if_owned() is True


def test_refresh_if_owned_bumps_ttl(redis_client) -> None:
    lock = HLEngineLock(redis_client, ttl_sec=30)
    lock.acquire()
    redis_client.expire(LOCK_KEY, 3)

    assert lock.refresh_if_owned() is True
    assert redis_client.ttl(LOCK_KEY) > 3


def test_heartbeat_keeps_lock_alive_and_stops_on_release(redis_client) -> None:
    lock = HLEngineLock(redis_client, ttl_sec=30, heartbeat_interval_sec=0.01)
    lock.acquire()
    redis_client.expire(LOCK_KEY, 3)

    lock.start_heartbeat()
    heartbeat_thread = lock._heartbeat
    assert heartbeat_thread is not None
    _wait_until(lambda: redis_client.ttl(LOCK_KEY) > 3)

    lock.release()
    heartbeat_thread.join(timeout=1.0)
    assert not heartbeat_thread.is_alive()
    assert not redis_client.exists(LOCK_KEY)


def test_heartbeat_thread_exits_when_lock_stolen(redis_client) -> None:
    lock = HLEngineLock(redis_client, ttl_sec=30, heartbeat_interval_sec=0.01)
    lock.acquire()
    lock.start_heartbeat()

    HLEngineLock(redis_client).acquire(steal=True)

    lock._heartbeat.join(timeout=1.0)
    assert not lock._heartbeat.is_alive()


def test_track_boundary_no_contracts_import() -> None:
    import venues.hyperliquid.engine_lock as module

    source = Path(module.__file__).read_text()
    assert "from contracts" not in source
    assert "import contracts" not in source


def _wait_until(condition, timeout_sec: float = 2.0) -> None:
    import time

    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.005)
    raise AssertionError("condition not met within timeout")


# --- run_hl.py wiring -------------------------------------------------------


def test_run_hl_parser_has_steal_lock_flag() -> None:
    import scripts.run_hl as run_hl

    args = run_hl._build_parser().parse_args([])
    assert args.steal_lock is False

    args = run_hl._build_parser().parse_args(["--steal-lock"])
    assert args.steal_lock is True


def test_run_hl_exits_when_lock_held(redis_client) -> None:
    import logging

    import scripts.run_hl as run_hl

    HLEngineLock(redis_client).acquire()
    wrapper = SimpleNamespace(client=redis_client)

    with pytest.raises(SystemExit) as exc_info:
        run_hl._acquire_engine_lock(
            wrapper, steal=False, logger=logging.getLogger("test")
        )

    assert exc_info.value.code == 1


def test_run_hl_acquires_and_heartbeats_when_free(redis_client) -> None:
    import logging

    import scripts.run_hl as run_hl

    wrapper = SimpleNamespace(client=redis_client)

    lock = run_hl._acquire_engine_lock(
        wrapper, steal=False, logger=logging.getLogger("test")
    )

    assert redis_client.exists(LOCK_KEY)
    assert lock._heartbeat is not None and lock._heartbeat.is_alive()
    lock.release()
