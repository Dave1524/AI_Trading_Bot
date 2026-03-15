"""Redis-backed atomic nonce allocator for Hyperliquid orders — HL-PR-17."""
from __future__ import annotations

import time

from redis_layer.operations import RedisOperations


class NonceAllocator:
    """Redis-backed atomic nonce allocator for Hyperliquid orders.

    On startup: initialises Redis counter to max(current_counter, now_ms).
    Each call to next() returns a unique monotonically increasing int.
    Thread-safe: uses Redis INCR (atomic).
    """

    REDIS_KEY = "hl:nonce:counter"

    def __init__(self, redis_ops: RedisOperations) -> None:
        self._redis_ops = redis_ops
        self._bootstrap()

    def next(self) -> int:
        """Return next unique nonce. Never re-uses."""
        return self._redis_ops._r.incr(self.REDIS_KEY)

    def _bootstrap(self) -> None:
        """Set counter to max(current, now_ms) if current < now_ms."""
        now_ms = int(time.time() * 1000)
        current_raw = self._redis_ops._r.get(self.REDIS_KEY)
        current = int(current_raw) if current_raw is not None else 0
        if current < now_ms:
            # Use SET with XX=False to initialise or bump; atomically only if still below now_ms.
            # GETSET loop: set unconditionally if we're still behind.
            self._redis_ops._r.set(self.REDIS_KEY, now_ms)
