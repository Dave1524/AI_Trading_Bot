"""Unit tests for SyncCycleLoop concern."""

from __future__ import annotations

import threading
from unittest.mock import MagicMock

import pytest

from agents.concerns.cycle_latency import CycleLatencyRecorder
from agents.concerns.latency_guard import LatencyGuard
from agents.concerns.redis_health import RedisHealthGuard
from agents.concerns.safe_state import SafeStateManager
from agents.concerns.sync_cycle_loop import SyncCycleLoop


class _CountingCycle:
    def __init__(self, max_cycles: int, shutdown_event: threading.Event) -> None:
        self._max = max_cycles
        self._shutdown = shutdown_event
        self.calls = 0

    def __call__(self) -> None:
        self.calls += 1
        if self.calls >= self._max:
            self._shutdown.set()


def _make_safe_state(redis_ops) -> SafeStateManager:
    return SafeStateManager(agent_name="t", redis_ops=redis_ops, ttl_sec=5)


class TestHappyPath:
    def test_runs_cycles_until_shutdown(self, redis_ops):
        shutdown = threading.Event()
        cycle = _CountingCycle(max_cycles=3, shutdown_event=shutdown)
        loop = SyncCycleLoop(
            agent_name="t",
            shutdown_event=shutdown,
            run_cycle=cycle,
            interval_sec_callable=lambda: 0.0,
            safe_state=_make_safe_state(redis_ops),
        )
        loop.run()
        assert cycle.calls == 3

    def test_calls_interval_callable_each_cycle(self, redis_ops):
        shutdown = threading.Event()
        cycle = _CountingCycle(max_cycles=2, shutdown_event=shutdown)
        interval_spy = MagicMock(return_value=0.0)
        loop = SyncCycleLoop(
            agent_name="t",
            shutdown_event=shutdown,
            run_cycle=cycle,
            interval_sec_callable=interval_spy,
            safe_state=_make_safe_state(redis_ops),
        )
        loop.run()
        assert interval_spy.call_count >= 2

    def test_records_cycle_latency_each_cycle(self, redis_ops):
        shutdown = threading.Event()
        cycle = _CountingCycle(max_cycles=3, shutdown_event=shutdown)
        recorder = MagicMock()
        loop = SyncCycleLoop(
            agent_name="t",
            shutdown_event=shutdown,
            run_cycle=cycle,
            interval_sec_callable=lambda: 0.0,
            safe_state=_make_safe_state(redis_ops),
            cycle_recorder=recorder,
        )
        loop.run()
        assert recorder.record.call_count == 3


class _FakeClient:
    def __init__(self, ping_sequence: list[bool], reconnect_results: list[bool]) -> None:
        self._pings = list(ping_sequence)
        self._reconnects = list(reconnect_results)

    def ping(self) -> bool:
        if not self._pings:
            return True
        return self._pings.pop(0)

    def reconnect(self, base_delay: float, max_delay: float) -> bool:
        if not self._reconnects:
            return True
        return self._reconnects.pop(0)


class TestRedisHealthPath:
    def test_pause_then_resume_on_disconnect(self, redis_ops):
        shutdown = threading.Event()
        cycle = _CountingCycle(max_cycles=1, shutdown_event=shutdown)
        client = _FakeClient(ping_sequence=[False, True], reconnect_results=[True])
        health = RedisHealthGuard(
            agent_name="t",
            redis_client=client,
            base_delay_sec=0.01,
            max_delay_sec=0.05,
        )
        pause = MagicMock()
        resume = MagicMock()
        loop = SyncCycleLoop(
            agent_name="t",
            shutdown_event=shutdown,
            run_cycle=cycle,
            interval_sec_callable=lambda: 0.0,
            safe_state=_make_safe_state(redis_ops),
            redis_health=health,
            pause_resume_callbacks=(pause, resume),
        )
        loop.run()
        pause.assert_called_once()
        resume.assert_called_once()
        assert cycle.calls == 1


class TestLatencyGuardPath:
    def test_over_budget_skips_cycle_and_recorder(self, redis_ops):
        shutdown = threading.Event()
        cycle = MagicMock()
        recorder = MagicMock()
        guard = MagicMock(spec=LatencyGuard)
        # First call fails (over budget), second succeeds — then shutdown.
        guard.check.side_effect = [False, True]

        def cycle_then_shutdown():
            cycle()
            shutdown.set()

        loop = SyncCycleLoop(
            agent_name="t",
            shutdown_event=shutdown,
            run_cycle=cycle_then_shutdown,
            interval_sec_callable=lambda: 0.0,
            safe_state=_make_safe_state(redis_ops),
            latency_guard=guard,
            cycle_recorder=recorder,
        )
        loop.run()
        assert cycle.call_count == 1
        assert recorder.record.call_count == 1


class TestCycleErrorPath:
    def test_exception_enters_safe_state_and_breaks(self, redis_ops):
        shutdown = threading.Event()

        def bad():
            raise RuntimeError("kaboom")

        safe_state = MagicMock(spec=SafeStateManager)
        loop = SyncCycleLoop(
            agent_name="t",
            shutdown_event=shutdown,
            run_cycle=bad,
            interval_sec_callable=lambda: 0.0,
            safe_state=safe_state,
        )
        loop.run()
        safe_state.enter.assert_called_once()
        reason = safe_state.enter.call_args.args[0]
        assert "cycle_error" in reason
        assert "kaboom" in reason


class TestShutdownEvent:
    def test_shutdown_set_during_sleep_exits(self, redis_ops):
        shutdown = threading.Event()
        cycle = MagicMock()
        cycle.side_effect = lambda: shutdown.set()
        loop = SyncCycleLoop(
            agent_name="t",
            shutdown_event=shutdown,
            run_cycle=cycle,
            interval_sec_callable=lambda: 5.0,
            safe_state=_make_safe_state(redis_ops),
        )
        loop.run()
        assert cycle.call_count == 1


class TestRunningCallback:
    def test_stops_when_running_callback_returns_false(self, redis_ops):
        shutdown = threading.Event()
        cycle = MagicMock()
        flag = {"on": True}

        def cycle_then_stop():
            cycle()
            flag["on"] = False

        loop = SyncCycleLoop(
            agent_name="t",
            shutdown_event=shutdown,
            run_cycle=cycle_then_stop,
            interval_sec_callable=lambda: 0.0,
            safe_state=_make_safe_state(redis_ops),
            running_callback=lambda: flag["on"],
        )
        loop.run()
        assert cycle.call_count == 1
