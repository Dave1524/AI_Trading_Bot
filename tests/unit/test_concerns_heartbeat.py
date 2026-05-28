"""Unit tests for HeartbeatPublisher concern."""

from __future__ import annotations

import json
import threading
import time
from unittest.mock import MagicMock

import pytest

from agents.concerns.heartbeat import HeartbeatPublisher
from contracts.enums import AgentStatus
from redis_layer.keys import system_health


@pytest.fixture
def status_callback():
    return lambda: AgentStatus.RUNNING


def _build_publisher(
    redis_ops,
    status_callback,
    *,
    agent_name: str = "test_agent",
    interval_sec: float = 0.01,
    ttl_sec: int = 5,
) -> HeartbeatPublisher:
    return HeartbeatPublisher(
        agent_name=agent_name,
        redis_ops=redis_ops,
        status_callback=status_callback,
        interval_sec=interval_sec,
        ttl_sec=ttl_sec,
    )


def _wait_for_writes(spy: MagicMock, min_calls: int, timeout: float = 1.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if spy.call_count >= min_calls:
            return
        time.sleep(0.005)
    raise AssertionError(f"only {spy.call_count} writes after {timeout}s")


class TestHeartbeatPayload:
    def test_writes_payload_to_system_health_key(self, redis_ops, status_callback):
        spy = MagicMock(wraps=redis_ops.string_set)
        redis_ops.string_set = spy  # type: ignore[method-assign]
        publisher = _build_publisher(redis_ops, status_callback)
        publisher.start()
        try:
            _wait_for_writes(spy, 1)
        finally:
            publisher.stop()
        key, value, *_ = spy.call_args_list[0].args
        assert key == system_health("test_agent")
        data = json.loads(value)
        assert data["agent"] == "test_agent"
        assert data["status"] == AgentStatus.RUNNING.value
        assert "timestamp" in data

    def test_uses_status_callback_for_each_write(self, redis_ops):
        statuses = [AgentStatus.RUNNING, AgentStatus.PAUSED, AgentStatus.RUNNING]
        idx = [0]

        def cb() -> AgentStatus:
            v = statuses[min(idx[0], len(statuses) - 1)]
            idx[0] += 1
            return v

        spy = MagicMock(wraps=redis_ops.string_set)
        redis_ops.string_set = spy  # type: ignore[method-assign]
        publisher = _build_publisher(redis_ops, cb)
        publisher.start()
        try:
            _wait_for_writes(spy, 3)
        finally:
            publisher.stop()
        observed = [json.loads(c.args[1])["status"] for c in spy.call_args_list[:3]]
        assert observed == [s.value for s in statuses]

    def test_passes_ttl_through_to_redis(self, redis_ops, status_callback):
        spy = MagicMock(wraps=redis_ops.string_set)
        redis_ops.string_set = spy  # type: ignore[method-assign]
        publisher = _build_publisher(redis_ops, status_callback, ttl_sec=42)
        publisher.start()
        try:
            _wait_for_writes(spy, 1)
        finally:
            publisher.stop()
        assert spy.call_args_list[0].kwargs.get("ttl") == 42


class TestHeartbeatLifecycle:
    def test_start_is_idempotent(self, redis_ops, status_callback):
        publisher = _build_publisher(redis_ops, status_callback)
        publisher.start()
        first_thread = publisher._thread
        publisher.start()
        try:
            assert publisher._thread is first_thread
        finally:
            publisher.stop()

    def test_stop_joins_when_loop_is_sleeping(self, redis_ops, status_callback):
        publisher = _build_publisher(
            redis_ops, status_callback, interval_sec=10.0
        )
        publisher.start()
        publisher.stop()
        assert publisher._thread is None or not publisher._thread.is_alive()

    def test_stop_is_idempotent_when_not_started(self, redis_ops, status_callback):
        publisher = _build_publisher(redis_ops, status_callback)
        publisher.stop()


class TestHeartbeatErrorHandling:
    def test_write_failure_logs_warning_and_continues(
        self, redis_ops, status_callback, caplog
    ):
        calls = {"n": 0}

        def flaky(key, value, ttl=None):
            calls["n"] += 1
            raise RuntimeError("boom")

        redis_ops.string_set = flaky  # type: ignore[method-assign]
        publisher = _build_publisher(redis_ops, status_callback)
        with caplog.at_level("WARNING"):
            publisher.start()
            try:
                deadline = time.time() + 1.0
                while time.time() < deadline and calls["n"] < 2:
                    time.sleep(0.005)
            finally:
                publisher.stop()
        assert calls["n"] >= 2
        assert any("Heartbeat write failed" in r.message for r in caplog.records)
