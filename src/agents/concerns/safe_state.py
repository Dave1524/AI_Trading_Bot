"""Safe-state manager — writes the HALTED heartbeat for an agent and logs critical."""

from __future__ import annotations

import json
import logging

from contracts.enums import AgentStatus
from redis_layer.keys import system_health
from redis_layer.operations import RedisOperations
from utils.time import now_timestamp

logger = logging.getLogger("polyscalper.agent.concerns.safe_state")


class SafeStateManager:
    """Writes a HALTED heartbeat to Redis (best-effort) and logs critical."""

    def __init__(
        self,
        agent_name: str,
        redis_ops: RedisOperations,
        ttl_sec: int,
    ) -> None:
        self._agent_name = agent_name
        self._redis_ops = redis_ops
        self._ttl_sec = ttl_sec

    def enter(self, reason: str) -> None:
        logger.critical(
            "[%s] SAFE STATE entered — reason: %s", self._agent_name, reason
        )
        try:
            payload = json.dumps(
                {
                    "status": AgentStatus.HALTED.value,
                    "timestamp": now_timestamp(),
                    "agent": self._agent_name,
                    "reason": reason,
                }
            )
            self._redis_ops.string_set(
                system_health(self._agent_name), payload, ttl=self._ttl_sec
            )
        except Exception:
            pass
