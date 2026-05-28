"""Cycle latency recorder — writes elapsed-per-cycle to metrics:latency:cycle (Polymarket)."""

from __future__ import annotations

import logging
import time

from redis_layer.keys import metrics_latency_cycle
from redis_layer.operations import RedisOperations
from utils.time import elapsed_ms

logger = logging.getLogger("polyscalper.agent.concerns.cycle_latency")

_TRIM_MAX_ENTRIES = 1000


class CycleLatencyRecorder:
    """Append per-cycle latency samples to the Polymarket sorted set."""

    def __init__(
        self,
        redis_ops: RedisOperations,
        agent_name: str,
        sla_ms: int = 500,
    ) -> None:
        self._redis_ops = redis_ops
        self._agent_name = agent_name
        self._sla_ms = sla_ms

    def record(self, cycle_start: float) -> None:
        cycle_latency_ms = int(elapsed_ms(cycle_start))
        self._write_sample(cycle_latency_ms)
        if cycle_latency_ms > self._sla_ms:
            logger.warning(
                "[%s] event=sla_breach latency_ms=%d",
                self._agent_name,
                cycle_latency_ms,
            )

    def _write_sample(self, latency_ms: int) -> None:
        try:
            key = metrics_latency_cycle()
            self._redis_ops.sorted_set_add(key, {str(latency_ms): time.time()})
            self._redis_ops.sorted_set_trim(key, _TRIM_MAX_ENTRIES)
        except Exception as e:
            logger.warning(
                "[%s] Cycle latency write failed: %s", self._agent_name, e
            )
