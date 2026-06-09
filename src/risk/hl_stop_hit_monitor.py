"""Anomalous stop-hit monitor (SPEC-009 S9.3; hl_exit_engine_feedback.md S8).

A burst of stop-outs in a short window is a signal that the market regime has
turned against the strategy (or that stops are mis-placed). This monitor keeps a
per-symbol sliding window of stop-hit timestamps; when ``max_consecutive_stop_hits``
land within ``stop_hit_window_sec`` it returns ``True`` so the executor can trip
the existing ``HLCircuitBreaker`` and activate the kill switch
(``"anomalous_stop_hits"``).

State is in-memory per-symbol deques (a restart clears history — the conservative
direction: a fresh process should not inherit a stale near-trip count). A
best-effort observability count is mirrored to ``hl:monitoring:metrics``.

FAIL-SAFE: ``record_stop_hit`` never raises. Any error (including a Redis error
on the observability write) returns ``False`` — a monitoring fault must never be
the thing that escalates to a kill switch.

HL track only: no ``contracts`` imports.
"""

from __future__ import annotations

import logging
import time
from collections import deque

from redis_layer.keys import hl_monitoring_metrics
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)

_DEFAULT_MAX_CONSECUTIVE_STOP_HITS = 5
_DEFAULT_STOP_HIT_WINDOW_SEC = 300.0


class HLStopHitMonitor:
    """Per-symbol sliding-window stop-hit counter (SPEC-009 S9.3)."""

    def __init__(self, redis_ops: RedisOperations, config: dict) -> None:
        self._ops = redis_ops
        self._max_hits = int(
            config.get("max_consecutive_stop_hits", _DEFAULT_MAX_CONSECUTIVE_STOP_HITS)
        )
        self._window_sec = float(
            config.get("stop_hit_window_sec", _DEFAULT_STOP_HIT_WINDOW_SEC)
        )
        self._hits: dict[str, deque[float]] = {}

    def record_stop_hit(self, symbol: str) -> bool:
        """Record a stop-hit for ``symbol``; return True when the window threshold is reached.

        Sliding window: timestamps older than ``stop_hit_window_sec`` are evicted
        before the count is taken. Fail-safe — any error returns ``False``.
        """
        try:
            now = time.time()
            window = self._hits.setdefault(symbol, deque())
            window.append(now)
            self._evict_expired(window, now)
            reached = len(window) >= self._max_hits
            self._publish_count(symbol, len(window))
            return reached
        except Exception:
            logger.warning(
                "HLStopHitMonitor.record_stop_hit failed for %s; returning False",
                symbol,
                exc_info=True,
            )
            return False

    def _evict_expired(self, window: deque[float], now: float) -> None:
        cutoff = now - self._window_sec
        while window and window[0] < cutoff:
            window.popleft()

    def _publish_count(self, symbol: str, count: int) -> None:
        """Mirror the in-window count to the monitoring hash (observability only)."""
        self._ops.hash_set(
            hl_monitoring_metrics(), {f"stop_hits_window:{symbol}": str(count)}
        )
