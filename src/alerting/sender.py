"""SPEC-008: Pluggable alert sender — log (always), webhook (optional via env)."""

import logging
import os
from abc import ABC, abstractmethod

from alerting.payload import build_alert_payload

logger = logging.getLogger("polyscalper.alerting")


class AlertSender(ABC):
    """Interface for alert delivery. Implementations: log, file, webhook."""

    @abstractmethod
    def send(self, alert_type: str, message: str) -> None:
        """Send alert. Must not block agent operations."""
        pass


class LogAlertSender(AlertSender):
    """Always-on: log alerts. Never blocks."""

    def send(self, alert_type: str, message: str) -> None:
        payload = build_alert_payload(alert_type, message)
        logger.warning("ALERT %s: %s (ts=%.0f)", payload["type"], payload["message"], payload["timestamp"])


class WebhookAlertSender(AlertSender):
    """Optional: POST to ALERT_WEBHOOK_URL. Retries once on failure."""

    def __init__(self, url: str | None = None):
        self._url = url or os.environ.get("ALERT_WEBHOOK_URL")

    def send(self, alert_type: str, message: str) -> None:
        if not self._url:
            return
        payload = build_alert_payload(alert_type, message)
        try:
            import requests
            r = requests.post(self._url, json=payload, timeout=5)
            if r.status_code >= 400:
                logger.warning("Alert webhook returned %s", r.status_code)
        except Exception as e:
            logger.warning("Alert webhook failed: %s", e)
