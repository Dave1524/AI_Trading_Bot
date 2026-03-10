"""HL-PR-09: Persistent kill switch for Hyperliquid trading.

Persists to Redis so the switch survives process restarts.
Key: hl:kill_switch ("1" = active, "0" = inactive)
"""

import logging

from redis_layer.keys import hl_kill_switch, hl_kill_switch_reason
from redis_layer.operations import RedisOperations

logger = logging.getLogger(__name__)


class HLKillSwitch:
    """Redis-persisted kill switch for Hyperliquid trading.

    Calling activate() halts all trading until deactivate() is called explicitly.
    State survives process restarts via Redis.
    """

    def __init__(self, redis_ops: RedisOperations) -> None:
        self._ops = redis_ops

    def activate(self, reason: str) -> None:
        """Activate kill switch with a human-readable reason."""
        try:
            self._ops.string_set(hl_kill_switch(), "1")
            self._ops.string_set(hl_kill_switch_reason(), reason)
            logger.warning("HL kill switch ACTIVATED: %s", reason)
        except Exception:
            logger.error("Failed to activate kill switch", exc_info=True)

    def is_active(self) -> bool:
        """Return True if kill switch is active."""
        try:
            val = self._ops.string_get(hl_kill_switch())
            return val == "1"
        except Exception:
            logger.error("Failed to read kill switch state; defaulting to inactive", exc_info=True)
            return False

    def deactivate(self) -> None:
        """Deactivate kill switch and clear the reason."""
        try:
            self._ops.string_set(hl_kill_switch(), "0")
            self._ops.delete(hl_kill_switch_reason())
            logger.info("HL kill switch deactivated")
        except Exception:
            logger.error("Failed to deactivate kill switch", exc_info=True)

    def get_reason(self) -> str | None:
        """Return the activation reason, or None if not active."""
        try:
            if not self.is_active():
                return None
            return self._ops.string_get(hl_kill_switch_reason())
        except Exception:
            logger.error("Failed to read kill switch reason", exc_info=True)
            return None
