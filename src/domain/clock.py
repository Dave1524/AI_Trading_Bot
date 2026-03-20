"""SystemClock — wall-clock ms with exchange-skew EMA tracking.

HL-PR-11: Timestamps + Clock Module (Exchange Time Alignment)
"""

import logging
import threading
import time

logger = logging.getLogger(__name__)


class SystemClock:
    """Wall-clock time in ms with EMA-smoothed exchange offset.

    Thread-safe: ``update_from_exchange`` acquires a lock; ``now_ms`` is lock-free
    for hot-path use.
    """

    ALPHA: float = 0.1  # EMA smoothing factor

    def __init__(self, redis_ops=None) -> None:
        # Import here to avoid circular dependencies at module level
        self._redis_ops = redis_ops
        self._offset_ms: float = 0.0
        self._lock = threading.Lock()
        # True after this clock wrote system:data_stale=1 due to skew; cleared on skew_ok recovery
        self._skew_set_stale: bool = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def now_ms(self) -> int:
        """Wall-clock time in milliseconds. Lock-free — safe on the hot path."""
        return int(time.time() * 1000)

    def update_from_exchange(self, exchange_ts_ms: int) -> None:
        """Update EMA offset: offset = α * (local_ms − exchange_ts_ms) + (1 − α) * offset."""
        local_ms = self.now_ms()
        sample = local_ms - exchange_ts_ms
        with self._lock:
            self._offset_ms = self.ALPHA * sample + (1.0 - self.ALPHA) * self._offset_ms

    def exchange_offset_ms(self) -> int:
        """Current EMA offset in milliseconds (rounded to int)."""
        with self._lock:
            return int(round(self._offset_ms))

    def align(self, exchange_ts_ms: int) -> int:
        """Normalise an incoming exchange timestamp: exchange_ts_ms + offset."""
        return exchange_ts_ms + self.exchange_offset_ms()

    def skew_ok(self, threshold_ms: int = 500) -> bool:
        """Return False if |offset| > threshold_ms.

        Side effects when False:
        - Logs a WARNING.
        - Writes ``system:data_stale = "1"`` to Redis if ``redis_ops`` was provided.

        When skew returns to OK after this instance had set stale for skew, writes
        ``system:data_stale = "0"`` so the halt flag is not stuck (does not clear
        stale set only by other components).
        """
        offset = self.exchange_offset_ms()
        if abs(offset) > threshold_ms:
            logger.warning(
                "Exchange clock skew detected: offset=%dms exceeds threshold=%dms",
                offset,
                threshold_ms,
            )
            if self._redis_ops is not None:
                self._redis_ops.string_set("system:data_stale", "1")
                self._skew_set_stale = True
            return False
        if self._redis_ops is not None and self._skew_set_stale:
            self._redis_ops.string_set("system:data_stale", "0")
            self._skew_set_stale = False
        return True
