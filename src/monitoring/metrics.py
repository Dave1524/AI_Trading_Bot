"""HL-PR-10: Metrics emitter — HINCRBY / HSET counters into hl:monitoring:metrics."""

from __future__ import annotations

import logging

from redis_layer.keys import hl_monitoring_metrics
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)


class MetricsEmitter:
    """Write monitoring counters to the hl:monitoring:metrics Redis hash.

    All methods are fail-safe — they log errors but never raise.
    """

    def __init__(self, redis_ops: RedisOperations) -> None:
        self._ops = redis_ops

    def increment(self, field: str, by: int = 1) -> None:
        """Atomically increment a counter field (HINCRBY)."""
        try:
            self._ops.hash_increment(hl_monitoring_metrics(), field, by)
        except Exception:
            logger.error("MetricsEmitter.increment failed for field=%s", field, exc_info=True)

    def set(self, field: str, value: int | float | str) -> None:
        """Set a field to an arbitrary value (HSET, stored as string)."""
        try:
            self._ops.hash_set(hl_monitoring_metrics(), {field: str(value)})
        except Exception:
            logger.error("MetricsEmitter.set failed for field=%s", field, exc_info=True)

    def get_all(self) -> dict:
        """Return all monitoring metrics. Returns {} on error."""
        try:
            return self._ops.hash_get(hl_monitoring_metrics())
        except Exception:
            logger.error("MetricsEmitter.get_all failed", exc_info=True)
            return {}
