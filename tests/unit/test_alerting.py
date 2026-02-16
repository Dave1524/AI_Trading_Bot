"""Unit tests for SPEC-008 alerting (payload builder, log sender)."""

import pytest

from alerting.payload import build_alert_payload
from alerting.sender import LogAlertSender


def test_build_alert_payload_redis_unavailable():
    p = build_alert_payload("redis_unavailable", "Connection refused")
    assert p["type"] == "redis_unavailable"
    assert p["message"] == "Connection refused"
    assert "timestamp" in p


def test_build_alert_payload_openrouter_unreachable():
    p = build_alert_payload("openrouter_unreachable", "> 5 min unreachable")
    assert p["type"] == "openrouter_unreachable"


def test_build_alert_payload_drawdown_safe_mode():
    p = build_alert_payload("drawdown_safe_mode", "5% drawdown triggered")
    assert p["type"] == "drawdown_safe_mode"


def test_build_alert_payload_cascading_failures():
    p = build_alert_payload("cascading_agent_failures", "3x consecutive heartbeat miss")
    assert p["type"] == "cascading_agent_failures"


def test_build_alert_payload_wallet_nonce():
    p = build_alert_payload("wallet_nonce_alert", "Nonce mismatch")
    assert p["type"] == "wallet_nonce_alert"


def test_build_alert_payload_with_timestamp():
    p = build_alert_payload("redis_unavailable", "test", timestamp=1234567890.0)
    assert p["timestamp"] == 1234567890.0


def test_log_sender_does_not_raise():
    s = LogAlertSender()
    s.send("redis_unavailable", "test message")
