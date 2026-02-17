"""SPEC-008: Alert payload builder — type, message, timestamp per failure type."""

import time
from typing import Literal

AlertType = Literal[
    "redis_unavailable",
    "openrouter_unreachable",
    "drawdown_safe_mode",
    "cascading_agent_failures",
    "wallet_nonce_alert",
    "executor_place_failure",
]


def build_alert_payload(
    alert_type: AlertType | str,
    message: str,
    *,
    timestamp: float | None = None,
) -> dict[str, str | float]:
    """Build alert payload for configured channel (log, webhook, email, SMS)."""
    return {
        "type": alert_type,
        "message": message,
        "timestamp": timestamp or time.time(),
    }
