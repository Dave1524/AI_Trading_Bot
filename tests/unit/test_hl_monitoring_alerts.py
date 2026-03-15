"""HL-PR-18: Unit tests for monitoring alerts."""
from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch

import fakeredis
import pytest

from config.schema import RedisConfig
from monitoring.alerts import (
    AlertManager,
    AlertThresholds,
    HLAlertSender,
    HLLogAlertSender,
    HLWebhookAlertSender,
)
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_redis_ops() -> RedisOperations:
    fake_server = fakeredis.FakeServer()
    rc = RedisClient(RedisConfig())
    rc._client = fakeredis.FakeRedis(server=fake_server, decode_responses=True)
    rc._connected = True
    return RedisOperations(rc)


# ---------------------------------------------------------------------------
# HLLogAlertSender
# ---------------------------------------------------------------------------

class TestHLLogAlertSender:
    def test_send_always_logs_at_warning(self, caplog):
        sender = HLLogAlertSender()
        with caplog.at_level(logging.WARNING, logger="monitoring.alerts"):
            sender.send("critical", "test_event", "test message", {"key": "val"})
        assert any("HL_ALERT" in r.message for r in caplog.records)

    def test_send_never_raises(self):
        sender = HLLogAlertSender()
        sender.send("critical", "x", "y", {})


# ---------------------------------------------------------------------------
# HLWebhookAlertSender
# ---------------------------------------------------------------------------

class TestHLWebhookAlertSender:
    def test_no_env_var_no_http_call(self, monkeypatch):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        sender = HLWebhookAlertSender()
        with patch("monitoring.alerts.requests.post") as mock_post:
            sender.send("critical", "ev", "msg", {})
        mock_post.assert_not_called()

    def test_env_var_set_fires_post(self, monkeypatch):
        monkeypatch.setenv("HL_ALERT_WEBHOOK_URL", "http://localhost:9999/webhook")
        sender = HLWebhookAlertSender()
        with patch("monitoring.alerts.requests.post") as mock_post:
            sender.send("warning", "ev", "msg", {"k": "v"})
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        assert kwargs["json"]["event"] == "ev"
        assert kwargs["json"]["level"] == "warning"

    def test_http_exception_does_not_propagate(self, monkeypatch):
        monkeypatch.setenv("HL_ALERT_WEBHOOK_URL", "http://localhost:9999/webhook")
        sender = HLWebhookAlertSender()
        with patch("monitoring.alerts.requests.post", side_effect=Exception("conn refused")):
            sender.send("critical", "ev", "msg", {})  # Must not raise


# ---------------------------------------------------------------------------
# AlertManager
# ---------------------------------------------------------------------------

class TestAlertManager:
    def test_alert_daily_loss_warning_level(self, monkeypatch, caplog):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()
        with caplog.at_level(logging.WARNING, logger="monitoring.alerts"):
            mgr.alert_daily_loss(0.015, 10_000)
        assert any("daily_loss" in r.message for r in caplog.records)

    def test_alert_daily_loss_critical_level(self, monkeypatch):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()
        sent = []

        class CaptureSender(HLLogAlertSender):
            def send(self, level, event, message, context):
                sent.append(level)
                super().send(level, event, message, context)

        mgr._senders = [CaptureSender()]
        mgr.alert_daily_loss(0.03, 10_000)  # 3% >= 2.5% critical threshold
        assert sent == ["critical"]

    def test_alert_daily_loss_warning_below_critical(self, monkeypatch):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()
        sent = []

        class CaptureSender(HLLogAlertSender):
            def send(self, level, event, message, context):
                sent.append(level)

        mgr._senders = [CaptureSender()]
        mgr.alert_daily_loss(0.015, 10_000)  # exactly at warn threshold, below critical
        assert sent == ["warning"]

    def test_alert_circuit_breaker(self, monkeypatch, caplog):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()
        with caplog.at_level(logging.WARNING, logger="monitoring.alerts"):
            mgr.alert_circuit_breaker("max_daily_loss")
        assert any("circuit_breaker" in r.message for r in caplog.records)

    def test_alert_kill_switch(self, monkeypatch, caplog):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()
        with caplog.at_level(logging.WARNING, logger="monitoring.alerts"):
            mgr.alert_kill_switch("manual_halt")
        assert any("kill_switch" in r.message for r in caplog.records)

    def test_alert_ws_disconnects(self, monkeypatch, caplog):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()
        with caplog.at_level(logging.WARNING, logger="monitoring.alerts"):
            mgr.alert_ws_disconnects(5)
        assert any("ws_disconnects" in r.message for r in caplog.records)

    def test_alert_data_stale(self, monkeypatch, caplog):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()
        with caplog.at_level(logging.WARNING, logger="monitoring.alerts"):
            mgr.alert_data_stale(45.0)
        assert any("data_stale" in r.message for r in caplog.records)

    def test_webhook_sender_added_when_env_set(self, monkeypatch):
        monkeypatch.setenv("HL_ALERT_WEBHOOK_URL", "http://localhost:9999/hook")
        mgr = AlertManager()
        types = [type(s).__name__ for s in mgr._senders]
        assert "HLLogAlertSender" in types
        assert "HLWebhookAlertSender" in types

    def test_no_webhook_sender_when_env_missing(self, monkeypatch):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()
        types = [type(s).__name__ for s in mgr._senders]
        assert "HLWebhookAlertSender" not in types

    def test_sender_exception_does_not_propagate(self, monkeypatch):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        mgr = AlertManager()

        class BrokenSender(HLAlertSender):
            def send(self, level, event, message, context):
                raise RuntimeError("broken!")

        mgr._senders = [BrokenSender()]
        mgr.alert_circuit_breaker("test")  # Must not raise

    def test_custom_thresholds(self, monkeypatch):
        monkeypatch.delenv("HL_ALERT_WEBHOOK_URL", raising=False)
        thresholds = AlertThresholds(daily_loss_pct_warn=0.01, daily_loss_pct_critical=0.02)
        mgr = AlertManager(thresholds=thresholds)
        sent = []

        class CaptureSender(HLLogAlertSender):
            def send(self, level, event, message, context):
                sent.append(level)

        mgr._senders = [CaptureSender()]
        mgr.alert_daily_loss(0.02, 10_000)  # >= custom critical threshold
        assert sent == ["critical"]


# ---------------------------------------------------------------------------
# OMS integration: circuit breaker trip → alert_manager called
# ---------------------------------------------------------------------------

class TestOMSAlertIntegration:
    def _make_oms(self, alert_manager=None):
        from execution.oms import OrderManagementSystem
        from execution.paper_sim import PaperSim
        from risk.hl_circuit_breakers import HLCircuitBreaker
        from risk.hl_kill_switch import HLKillSwitch
        from risk.hl_limits import HLRiskLimits

        ops = _make_redis_ops()
        paper_sim = PaperSim()
        risk_limits = HLRiskLimits({})
        kill_switch = HLKillSwitch(ops)
        circuit_breaker = HLCircuitBreaker(ops, {})

        kwargs = dict(
            paper_sim=paper_sim,
            risk_limits=risk_limits,
            kill_switch=kill_switch,
            circuit_breaker=circuit_breaker,
            redis_ops=ops,
        )
        if alert_manager is not None:
            kwargs["alert_manager"] = alert_manager

        oms = OrderManagementSystem(**kwargs)
        return oms, kill_switch, circuit_breaker

    def _make_signal(self):
        from domain.types import Side
        from strategy.base import Signal
        return Signal(
            symbol="BTC",
            side=Side.LONG,
            size=0.01,
            confidence=0.8,
            setup_id="test_setup",
        )

    def test_circuit_breaker_trip_calls_alert(self):
        """When OMS sees circuit_breaker tripped, it calls alert_manager.alert_circuit_breaker."""
        alert_manager = MagicMock(spec=AlertManager)
        oms, kill_switch, circuit_breaker = self._make_oms(alert_manager)

        # Trip the circuit breaker by setting tripped_at in Redis
        circuit_breaker._trip("test_trip")

        signal = self._make_signal()
        result = oms.submit(signal, l2_snapshot={"bids": [], "asks": []})
        assert result.filled is False
        assert result.reject_reason == "circuit_breaker"
        alert_manager.alert_circuit_breaker.assert_called_once()

    def test_kill_switch_active_calls_alert(self):
        """When OMS sees kill switch active, it calls alert_manager.alert_kill_switch."""
        alert_manager = MagicMock(spec=AlertManager)
        oms, kill_switch, circuit_breaker = self._make_oms(alert_manager)

        kill_switch.activate("test_reason")

        signal = self._make_signal()
        result = oms.submit(signal, l2_snapshot={"bids": [], "asks": []})
        assert result.filled is False
        assert result.reject_reason == "kill_switch"
        alert_manager.alert_kill_switch.assert_called_once()

    def test_no_alert_manager_does_not_crash(self):
        """OMS with no alert_manager (default None) should still work normally."""
        oms, kill_switch, circuit_breaker = self._make_oms()  # no alert_manager

        circuit_breaker._trip("test_trip")

        signal = self._make_signal()
        result = oms.submit(signal, l2_snapshot={"bids": [], "asks": []})
        assert result.reject_reason == "circuit_breaker"
