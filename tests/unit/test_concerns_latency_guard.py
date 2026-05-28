"""Unit tests for LatencyGuard concern."""

from __future__ import annotations

import logging
import time

import pytest

from agents.concerns.latency_guard import LatencyGuard


class TestLatencyGuardCheck:
    @pytest.mark.parametrize(
        "elapsed_sec, budget_ms, expected",
        [
            (0.0, 500, True),
            (0.1, 500, True),
            (0.4, 500, True),
            (0.6, 500, False),
            (1.0, 500, False),
        ],
    )
    def test_check_returns_expected(self, elapsed_sec, budget_ms, expected):
        guard = LatencyGuard(agent_name="test", budget_ms=budget_ms)
        cycle_start = time.time() - elapsed_sec
        assert guard.check(cycle_start) is expected

    def test_over_budget_logs_warning(self, caplog):
        guard = LatencyGuard(agent_name="executor", budget_ms=100)
        cycle_start = time.time() - 0.5
        with caplog.at_level(logging.WARNING):
            guard.check(cycle_start)
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert warnings
        msg = warnings[0].getMessage()
        assert "executor" in msg
        assert "abstain" in msg.lower()

    def test_under_budget_no_warning(self, caplog):
        guard = LatencyGuard(agent_name="ta", budget_ms=500)
        with caplog.at_level(logging.WARNING):
            guard.check(time.time())
        assert not any(
            "abstain" in r.getMessage().lower() for r in caplog.records
        )
