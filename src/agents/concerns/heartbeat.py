"""Heartbeat publisher — writes agent status JSON to system:health:{agent} on a timer."""

from __future__ import annotations

import json
import logging
import threading
from typing import Callable

from contracts.enums import AgentStatus
from redis_layer.keys import system_health
from redis_layer.operations import RedisOperations
from utils.time import now_timestamp

logger = logging.getLogger("polyscalper.agent.concerns.heartbeat")

_JOIN_TIMEOUT_SEC = 2.0


class HeartbeatPublisher:
    """Periodic heartbeat writer.

    Spawns a daemon thread on `start()` that writes a JSON status payload
    to `system:health:{agent}` every `interval_sec`. Failure to write is
    logged at WARNING and does not raise.
    """

    def __init__(
        self,
        agent_name: str,
        redis_ops: RedisOperations,
        status_callback: Callable[[], AgentStatus],
        interval_sec: float,
        ttl_sec: int,
    ) -> None:
        self._agent_name = agent_name
        self._redis_ops = redis_ops
        self._status_callback = status_callback
        self._interval_sec = interval_sec
        self._ttl_sec = ttl_sec
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name=f"{self._agent_name}-heartbeat"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=_JOIN_TIMEOUT_SEC)
        self._thread = None

    def _loop(self) -> None:
        key = system_health(self._agent_name)
        while not self._stop_event.is_set():
            self._write_once(key)
            self._stop_event.wait(timeout=self._interval_sec)

    def _write_once(self, key: str) -> None:
        try:
            payload = json.dumps(
                {
                    "status": self._status_callback().value,
                    "timestamp": now_timestamp(),
                    "agent": self._agent_name,
                }
            )
            self._redis_ops.string_set(key, payload, ttl=self._ttl_sec)
        except Exception as e:
            logger.warning("[%s] Heartbeat write failed: %s", self._agent_name, e)
