"""Unit tests for RedisHealthGuard concern."""

from __future__ import annotations

import threading

import pytest

from agents.concerns.redis_health import RedisHealthGuard


class _FakeClient:
    def __init__(
        self,
        ping_results: list[bool] | None = None,
        reconnect_results: list[bool] | None = None,
    ) -> None:
        self._ping_results = list(ping_results or [True])
        self._reconnect_results = list(reconnect_results or [True])
        self.reconnect_calls = 0

    def ping(self) -> bool:
        if not self._ping_results:
            return True
        return self._ping_results.pop(0)

    def reconnect(self, base_delay: float, max_delay: float) -> bool:
        self.reconnect_calls += 1
        if not self._reconnect_results:
            return True
        return self._reconnect_results.pop(0)


class TestIsHealthy:
    def test_returns_true_when_ping_succeeds(self):
        client = _FakeClient(ping_results=[True])
        guard = RedisHealthGuard(
            agent_name="t", redis_client=client, base_delay_sec=0.01, max_delay_sec=0.05
        )
        assert guard.is_healthy() is True

    def test_returns_false_when_ping_fails(self):
        client = _FakeClient(ping_results=[False])
        guard = RedisHealthGuard(
            agent_name="t", redis_client=client, base_delay_sec=0.01, max_delay_sec=0.05
        )
        assert guard.is_healthy() is False


class TestWaitUntilReconnected:
    def test_returns_true_on_first_success(self):
        client = _FakeClient(reconnect_results=[True])
        guard = RedisHealthGuard(
            agent_name="t", redis_client=client, base_delay_sec=0.01, max_delay_sec=0.05
        )
        shutdown = threading.Event()
        assert guard.wait_until_reconnected(shutdown) is True
        assert client.reconnect_calls == 1

    def test_returns_true_after_failing_attempts(self):
        client = _FakeClient(reconnect_results=[False, False, True])
        guard = RedisHealthGuard(
            agent_name="t", redis_client=client, base_delay_sec=0.01, max_delay_sec=0.05
        )
        shutdown = threading.Event()
        assert guard.wait_until_reconnected(shutdown) is True
        assert client.reconnect_calls == 3

    def test_returns_false_when_shutdown_event_already_set(self):
        client = _FakeClient(reconnect_results=[False, False])
        guard = RedisHealthGuard(
            agent_name="t", redis_client=client, base_delay_sec=0.01, max_delay_sec=0.05
        )
        shutdown = threading.Event()
        shutdown.set()
        assert guard.wait_until_reconnected(shutdown) is False
        assert client.reconnect_calls == 0

    def test_returns_false_when_shutdown_set_between_attempts(self):
        client = _FakeClient(reconnect_results=[False, False, False, False])
        guard = RedisHealthGuard(
            agent_name="t", redis_client=client, base_delay_sec=0.01, max_delay_sec=0.05
        )
        shutdown = threading.Event()

        original_reconnect = client.reconnect

        def reconnect_then_shutdown(base_delay, max_delay):
            result = original_reconnect(base_delay, max_delay)
            shutdown.set()
            return result

        client.reconnect = reconnect_then_shutdown  # type: ignore[method-assign]
        assert guard.wait_until_reconnected(shutdown) is False
