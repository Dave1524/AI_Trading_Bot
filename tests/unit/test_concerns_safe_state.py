"""Unit tests for SafeStateManager concern."""

from __future__ import annotations

import json
import logging

import pytest

from agents.concerns.safe_state import SafeStateManager
from contracts.enums import AgentStatus
from redis_layer.keys import system_health


class TestSafeStateEnter:
    def test_writes_halted_payload(self, redis_ops):
        manager = SafeStateManager(
            agent_name="test_agent", redis_ops=redis_ops, ttl_sec=5
        )
        manager.enter("drawdown_exceeded")
        raw = redis_ops.string_get(system_health("test_agent"))
        data = json.loads(raw)
        assert data["status"] == AgentStatus.HALTED.value
        assert data["agent"] == "test_agent"
        assert data["reason"] == "drawdown_exceeded"
        assert "timestamp" in data

    def test_logs_critical_with_agent_and_reason(self, redis_ops, caplog):
        manager = SafeStateManager(
            agent_name="risk", redis_ops=redis_ops, ttl_sec=5
        )
        with caplog.at_level(logging.CRITICAL):
            manager.enter("daily_loss_cap")
        critical = [r for r in caplog.records if r.levelno == logging.CRITICAL]
        assert critical, "expected a critical log record"
        msg = critical[0].getMessage()
        assert "risk" in msg
        assert "daily_loss_cap" in msg

    def test_tolerates_redis_failure(self, redis_ops, caplog):
        def boom(*args, **kwargs):
            raise RuntimeError("redis down")

        redis_ops.string_set = boom  # type: ignore[method-assign]
        manager = SafeStateManager(
            agent_name="ta", redis_ops=redis_ops, ttl_sec=5
        )
        with caplog.at_level(logging.CRITICAL):
            manager.enter("any_reason")

    def test_ttl_passed_through(self, redis_ops):
        from unittest.mock import MagicMock

        spy = MagicMock(wraps=redis_ops.string_set)
        redis_ops.string_set = spy  # type: ignore[method-assign]
        manager = SafeStateManager(
            agent_name="executor", redis_ops=redis_ops, ttl_sec=11
        )
        manager.enter("reason")
        assert spy.call_args.kwargs.get("ttl") == 11
