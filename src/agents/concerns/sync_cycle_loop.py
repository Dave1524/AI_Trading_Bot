"""Sync cycle loop — orchestrates the per-cycle gates (health, latency, record)."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from agents.concerns.cycle_latency import CycleLatencyRecorder
from agents.concerns.latency_guard import LatencyGuard
from agents.concerns.redis_health import RedisHealthGuard
from agents.concerns.safe_state import SafeStateManager

logger = logging.getLogger("polyscalper.agent.concerns.sync_cycle_loop")


class SyncCycleLoop:
    """Standard sync-agent loop assembled from opt-in concerns.

    The loop runs `run_cycle()` repeatedly while not shut down, applying
    optional pre-cycle gates (Redis health, latency budget) and an optional
    post-cycle latency recorder. On unexpected `run_cycle` exceptions, the
    safe-state manager is invoked and the loop exits.
    """

    def __init__(
        self,
        agent_name: str,
        shutdown_event: threading.Event,
        run_cycle: Callable[[], None],
        interval_sec_callable: Callable[[], float],
        safe_state: SafeStateManager,
        redis_health: RedisHealthGuard | None = None,
        latency_guard: LatencyGuard | None = None,
        cycle_recorder: CycleLatencyRecorder | None = None,
        running_callback: Callable[[], bool] | None = None,
        pause_resume_callbacks: tuple[Callable[[], None], Callable[[], None]] | None = None,
    ) -> None:
        self._agent_name = agent_name
        self._shutdown_event = shutdown_event
        self._run_cycle = run_cycle
        self._interval_sec_callable = interval_sec_callable
        self._safe_state = safe_state
        self._redis_health = redis_health
        self._latency_guard = latency_guard
        self._cycle_recorder = cycle_recorder
        self._running_callback = running_callback
        self._pause_resume = pause_resume_callbacks

    def run(self) -> None:
        while self._should_continue():
            cycle_start = time.time()

            if self._redis_health is not None and not self._redis_health.is_healthy():
                self._handle_redis_disconnect()
                continue

            if self._latency_guard is not None and not self._latency_guard.check(cycle_start):
                self._sleep_remaining(cycle_start)
                continue

            if not self._run_cycle_safely():
                break

            if self._cycle_recorder is not None:
                self._cycle_recorder.record(cycle_start)

            self._sleep_remaining(cycle_start)

    def _should_continue(self) -> bool:
        if self._shutdown_event.is_set():
            return False
        if self._running_callback is not None and not self._running_callback():
            return False
        return True

    def _handle_redis_disconnect(self) -> None:
        if self._pause_resume is not None:
            self._pause_resume[0]()
        assert self._redis_health is not None
        self._redis_health.wait_until_reconnected(self._shutdown_event)
        if self._pause_resume is not None:
            self._pause_resume[1]()

    def _run_cycle_safely(self) -> bool:
        try:
            self._run_cycle()
            return True
        except Exception as e:
            logger.error("[%s] Cycle error: %s", self._agent_name, e)
            self._safe_state.enter(f"cycle_error: {e}")
            return False

    def _sleep_remaining(self, cycle_start: float) -> None:
        elapsed = time.time() - cycle_start
        interval = self._interval_sec_callable()
        remaining = interval - elapsed
        if remaining > 0:
            self._shutdown_event.wait(timeout=remaining)
