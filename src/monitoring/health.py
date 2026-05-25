"""HL-PR-10: Health checker — ws connectivity, data freshness, kill switch, event age."""

from __future__ import annotations

import logging
import time

from redis_layer.keys import system_data_stale
from redis_layer.operations import RedisOperations
from risk.hl_kill_switch import HLKillSwitch

logger = logging.getLogger(__name__)


class HealthChecker:
    """Check system health across WS connectivity, data freshness, and kill switch.

    ws_client is duck-typed — must have .get_stats() → dict with
    "subscription_count" (and optionally "disconnect_count").
    """

    def __init__(self, ws_client: object, redis_ops: RedisOperations, kill_switch: HLKillSwitch) -> None:
        self._ws = ws_client
        self._ops = redis_ops
        self._ks = kill_switch
        self._last_event_ts: float = time.time()

    def record_event(self) -> None:
        """Record that a live event was just received."""
        self._last_event_ts = time.time()

    def check(self) -> dict:
        """Return current health snapshot.

        Returns:
            ws_connected: bool         — subscription_count > 0 in ws stats
            data_fresh: bool           — system:data_stale key is absent or not "1"
            kill_switch_active: bool   — kill switch is active
            last_event_age_sec: float  — seconds since last recorded event
        """
        # WS connectivity
        try:
            stats = self._ws.get_stats()
            ws_connected = int(stats.get("subscription_count", 0)) > 0
        except Exception:
            logger.warning("HealthChecker: failed to read ws stats", exc_info=True)
            ws_connected = False
        try:
            self._ops.string_set("hl:ws:connected", "1" if ws_connected else "0")
        except Exception:
            logger.warning("HealthChecker: failed to write hl:ws:connected", exc_info=True)

        # Data freshness
        try:
            stale_val = self._ops.string_get(system_data_stale())
            data_fresh = stale_val != "1"
        except Exception:
            logger.warning("HealthChecker: failed to read data_stale key", exc_info=True)
            data_fresh = False

        # Kill switch
        try:
            kill_switch_active = self._ks.is_active()
        except Exception:
            logger.warning("HealthChecker: failed to read kill switch", exc_info=True)
            kill_switch_active = False

        return {
            "ws_connected": ws_connected,
            "data_fresh": data_fresh,
            "kill_switch_active": kill_switch_active,
            "last_event_age_sec": time.time() - self._last_event_ts,
        }

    def check_and_halt_if_stale(self, max_event_age_sec: float = 30.0) -> dict:
        """Run check() and activate kill switch when data is stale.

        Implements CLAUDE.md rule: "Data staleness >30s → halt trading".
        Halts on either system:data_stale="1" or last_event_age_sec > max_event_age_sec.
        """
        health = self.check()
        if health["data_fresh"] and health["last_event_age_sec"] <= max_event_age_sec:
            return health
        try:
            self._ks.activate("data_stale")
        except Exception:
            logger.warning(
                "HealthChecker: failed to activate kill switch on stale data",
                exc_info=True,
            )
        return health
