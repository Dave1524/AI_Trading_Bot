"""Redis health guard — ping + reconnect loop, exposed without owning a thread."""

from __future__ import annotations

import logging
import threading

from redis_layer.client import RedisClient

logger = logging.getLogger("polyscalper.agent.concerns.redis_health")


class RedisHealthGuard:
    """Check Redis health and block until reconnected (AC-01)."""

    def __init__(
        self,
        agent_name: str,
        redis_client: RedisClient,
        base_delay_sec: float,
        max_delay_sec: float,
    ) -> None:
        self._agent_name = agent_name
        self._redis_client = redis_client
        self._base_delay_sec = base_delay_sec
        self._max_delay_sec = max_delay_sec

    def is_healthy(self) -> bool:
        return self._redis_client.ping()

    def wait_until_reconnected(self, shutdown_event: threading.Event) -> bool:
        while not shutdown_event.is_set():
            if self._redis_client.reconnect(
                self._base_delay_sec, self._max_delay_sec
            ):
                return True
            if shutdown_event.is_set():
                return False
        return False
