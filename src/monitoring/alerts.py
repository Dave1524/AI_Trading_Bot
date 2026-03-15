"""HL-PR-18: Monitoring alert senders and AlertManager.

Two implementations:
- HLLogAlertSender: always active, logs at WARNING
- HLWebhookAlertSender: fires HTTP POST to HL_ALERT_WEBHOOK_URL env var if set
"""
from __future__ import annotations

import abc
import logging
import os
import time
from dataclasses import dataclass

import requests

logger = logging.getLogger(__name__)


@dataclass
class AlertThresholds:
    daily_loss_pct_warn: float = 0.015       # 50% of default 3% daily cap
    daily_loss_pct_critical: float = 0.025   # 83% of cap
    ws_disconnect_count_warn: int = 3


class HLAlertSender(abc.ABC):
    @abc.abstractmethod
    def send(self, level: str, event: str, message: str, context: dict) -> None:
        """Send alert. Must never raise."""


class HLLogAlertSender(HLAlertSender):
    def send(self, level: str, event: str, message: str, context: dict) -> None:
        logger.warning("HL_ALERT level=%s event=%s msg=%s ctx=%s", level, event, message, context)


class HLWebhookAlertSender(HLAlertSender):
    """Fires POST to HL_ALERT_WEBHOOK_URL if set. Fail-safe."""

    def send(self, level: str, event: str, message: str, context: dict) -> None:
        url = os.getenv("HL_ALERT_WEBHOOK_URL")
        if not url:
            return
        try:
            requests.post(
                url,
                json={
                    "level": level,
                    "event": event,
                    "message": message,
                    "context": context,
                    "ts": time.time(),
                },
                timeout=5,
            )
        except Exception:
            logger.warning("HL_ALERT webhook failed", exc_info=True)


class AlertManager:
    def __init__(self, thresholds: AlertThresholds | None = None) -> None:
        self._thresholds = thresholds or AlertThresholds()
        self._senders: list[HLAlertSender] = [HLLogAlertSender()]
        if os.getenv("HL_ALERT_WEBHOOK_URL"):
            self._senders.append(HLWebhookAlertSender())

    def _emit(self, level: str, event: str, message: str, context: dict) -> None:
        for s in self._senders:
            try:
                s.send(level, event, message, context)
            except Exception:
                pass  # log sender never raises; webhook is fail-safe

    def alert_daily_loss(self, pct: float, capital: float) -> None:
        level = "critical" if pct >= self._thresholds.daily_loss_pct_critical else "warning"
        self._emit(level, "daily_loss", f"Daily loss {pct:.2%} of capital", {"pct": pct, "capital": capital})

    def alert_circuit_breaker(self, reason: str) -> None:
        self._emit("critical", "circuit_breaker_trip", f"Circuit breaker tripped: {reason}", {"reason": reason})

    def alert_kill_switch(self, reason: str) -> None:
        self._emit("critical", "kill_switch_activated", f"Kill switch activated: {reason}", {"reason": reason})

    def alert_ws_disconnects(self, count: int) -> None:
        self._emit("warning", "ws_disconnects", f"WS disconnect count: {count}", {"count": count})

    def alert_data_stale(self, age_sec: float) -> None:
        self._emit("critical", "data_stale", f"Market data stale for {age_sec:.0f}s", {"age_sec": age_sec})
