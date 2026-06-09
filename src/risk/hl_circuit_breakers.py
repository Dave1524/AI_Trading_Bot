"""HL-PR-09: Circuit breakers for Hyperliquid trading.

Trips on:
  - ≥5 consecutive order rejects
  - ≥3 slippage breaches in last 10 trades
  - ≥3 WS disconnects in last 60 seconds

Auto-resets after cooldown_sec (default 300s). State persists to Redis.
"""

import json
import logging
import time as time

from redis_layer.keys import hl_circuit_breaker_state
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)

_EMPTY_STATE = {
    "consecutive_rejects": "0",
    "slippage_history": "[]",
    "ws_disconnect_times": "[]",
    "tripped_at": "",
    "trip_reason": "",
}


class HLCircuitBreaker:
    """Circuit breaker for Hyperliquid trading.

    All state stored in Redis hash so it persists across restarts.
    All methods are fail-safe — they log errors but never raise.
    """

    def __init__(self, redis_ops: RedisOperations, config: dict) -> None:
        self._ops = redis_ops
        self._cooldown_sec: float = float(config.get("cooldown_sec", 300))
        self._max_consecutive_rejects: int = int(config.get("max_consecutive_rejects", 5))
        self._max_slippage_breaches: int = int(config.get("max_slippage_breaches_in_window", 3))
        self._slippage_window: int = int(config.get("slippage_window", 10))
        self._max_ws_disconnects: int = int(config.get("max_ws_disconnects_in_window", 3))
        self._ws_disconnect_window_sec: float = float(config.get("ws_disconnect_window_sec", 60))

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_state(self) -> dict:
        try:
            state = self._ops.hash_get(hl_circuit_breaker_state())
            return state if state else {}
        except Exception:
            logger.warning("CB: failed to read state", exc_info=True)
            return {}

    def _set_fields(self, fields: dict) -> None:
        try:
            self._ops.hash_set(hl_circuit_breaker_state(), fields)
        except Exception:
            logger.warning("CB: failed to write state", exc_info=True)

    def _trip(self, reason: str) -> None:
        self._set_fields({
            "tripped_at": str(time.time()),
            "trip_reason": reason,
        })
        logger.warning("HL circuit breaker TRIPPED: %s", reason)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def record_reject(self) -> None:
        """Record a failed/rejected order. Trips if consecutive rejects >= threshold."""
        try:
            state = self._get_state()
            count = int(state.get("consecutive_rejects", "0") or "0") + 1
            self._set_fields({"consecutive_rejects": str(count)})
            if count >= self._max_consecutive_rejects:
                self._trip("consecutive_rejects")
        except Exception:
            logger.warning("CB.record_reject: unexpected error", exc_info=True)

    def record_successful_order(self) -> None:
        """Reset consecutive reject counter on a successful order."""
        try:
            self._set_fields({"consecutive_rejects": "0"})
        except Exception:
            logger.warning("CB.record_successful_order: unexpected error", exc_info=True)

    def record_flatten(self) -> None:
        """Record a protective FLATTEN (SPEC-009 S9.3) — NOT a reject.

        A protective flatten (stop-verify failure, stop-place error, time stop,
        stop/target hit) is a deliberate exit, not an order failure. It must never
        count toward the consecutive-reject trip. This counter is monitoring-only:
        it does not trip the breaker. Fail-safe — never raises.
        """
        try:
            state = self._get_state()
            count = int(state.get("flatten_count", "0") or "0") + 1
            self._set_fields({"flatten_count": str(count)})
        except Exception:
            logger.warning("CB.record_flatten: unexpected error", exc_info=True)

    def record_slippage_breach(self, breached: bool) -> None:
        """Record a trade slippage result. Trips if breaches in window >= threshold."""
        try:
            state = self._get_state()
            history_raw = state.get("slippage_history", "[]") or "[]"
            history: list = json.loads(history_raw)
            history.append(1 if breached else 0)
            # Keep only last slippage_window entries
            history = history[-self._slippage_window:]
            self._set_fields({"slippage_history": json.dumps(history)})
            if sum(history) >= self._max_slippage_breaches:
                self._trip("slippage_breaches")
        except Exception:
            logger.warning("CB.record_slippage_breach: unexpected error", exc_info=True)

    def record_ws_disconnect(self) -> None:
        """Record a WebSocket disconnect event. Trips if disconnects in window >= threshold."""
        try:
            state = self._get_state()
            times_raw = state.get("ws_disconnect_times", "[]") or "[]"
            times: list = json.loads(times_raw)
            now = time.time()
            times.append(now)
            # Filter to events within the window
            cutoff = now - self._ws_disconnect_window_sec
            times = [t for t in times if t > cutoff]
            self._set_fields({"ws_disconnect_times": json.dumps(times)})
            if len(times) >= self._max_ws_disconnects:
                self._trip("ws_disconnects")
        except Exception:
            logger.warning("CB.record_ws_disconnect: unexpected error", exc_info=True)

    def is_tripped(self) -> bool:
        """Return True if circuit breaker is active (within cooldown window)."""
        try:
            state = self._get_state()
            tripped_at_raw = state.get("tripped_at", "") or ""
            if not tripped_at_raw:
                return False
            tripped_at = float(tripped_at_raw)
            if time.time() - tripped_at >= self._cooldown_sec:
                self.reset()
                return False
            return True
        except Exception:
            logger.warning("CB.is_tripped: unexpected error; defaulting False", exc_info=True)
            return False

    def reset(self) -> None:
        """Force-reset all circuit breaker state regardless of cooldown."""
        try:
            self._set_fields({
                "consecutive_rejects": "0",
                "slippage_history": "[]",
                "ws_disconnect_times": "[]",
                "tripped_at": "",
                "trip_reason": "",
            })
            logger.info("HL circuit breaker reset")
        except Exception:
            logger.warning("CB.reset: unexpected error", exc_info=True)
