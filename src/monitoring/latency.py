"""HL latency tracking: per-stage sorted set tracker and percentile computation."""

import logging
import statistics
import time

from redis_layer.keys import hl_latency
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.monitoring")

VALID_STAGES: frozenset[str] = frozenset(
    {"ingest", "feature", "signal", "risk", "oms", "fill", "e2e"}
)

DEFAULT_BUDGETS: dict[str, float] = {
    "ingest": 50.0,
    "feature": 10.0,
    "signal": 20.0,
    "risk": 20.0,
    "oms": 50.0,
    "fill": 100.0,
    "e2e": 200.0,
}


def compute_percentiles(values: list[float]) -> dict:
    """Return {p50, p95, p99, min, max, count} for a list of latency values.

    Empty list → all 0.0 with count=0.
    Algorithm: sorted list, statistics.median for p50, index int(0.95*n) for p95/p99.
    """
    if not values:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0, "min": 0.0, "max": 0.0, "count": 0}
    s = sorted(values)
    n = len(s)
    return {
        "p50": statistics.median(s),
        "p95": s[min(int(0.95 * n), n - 1)],
        "p99": s[min(int(0.99 * n), n - 1)],
        "min": s[0],
        "max": s[-1],
        "count": n,
    }


class LatencyTracker:
    """Records per-stage latency measurements to Redis sorted sets."""

    def __init__(self, redis_ops: RedisOperations) -> None:
        self._ops = redis_ops

    def record(self, stage: str, latency_ms: float) -> None:
        """Append latency sample to hl:latency:{stage}; trim to 1000 entries."""
        ts_ms = int(time.time() * 1000)
        member = f"{ts_ms}:{latency_ms:.3f}"
        key = hl_latency(stage)
        self._ops.sorted_set_add(key, {member: latency_ms})
        self._ops.sorted_set_trim(key, 1000)

    def get_percentiles(self, stage: str) -> dict:
        """Return {p50, p95, p99, max, count} for the given stage."""
        entries = self._ops.sorted_set_range(hl_latency(stage), "-inf", "+inf")
        values = [score for _, score in entries]
        return compute_percentiles(values)

    def check_budgets(self, budgets: dict[str, float] | None = None) -> list[str]:
        """Return list of stage names where P95 > budget; logs WARNING per breach."""
        budgets = budgets or DEFAULT_BUDGETS
        breached: list[str] = []
        for stage in sorted(VALID_STAGES):
            p = self.get_percentiles(stage)
            if p["count"] == 0:
                continue
            budget = budgets.get(stage, float("inf"))
            if p["p95"] > budget:
                logger.warning(
                    "latency budget breached: %s P95=%.1fms > %.0fms",
                    stage,
                    p["p95"],
                    budget,
                )
                breached.append(stage)
        return breached
