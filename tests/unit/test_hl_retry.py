"""Unit tests for RetryOrchestrator — HL-PR-17."""
from __future__ import annotations

from unittest.mock import MagicMock, patch
import pytest

from execution.errors import RetryableError, RejectError, RiskStopError
from execution.retry import RetryOrchestrator


class TestRetryableError:
    def test_retried_max_times_then_re_raised(self):
        call_count = 0

        def failing_fn():
            nonlocal call_count
            call_count += 1
            raise RetryableError("timeout")

        orchestrator = RetryOrchestrator(max_retries=3, base_delay_sec=0.0)
        with pytest.raises(RetryableError):
            orchestrator.run(failing_fn)

        # 1 initial + 3 retries = 4 calls total
        assert call_count == 4

    def test_succeeds_on_second_attempt(self):
        call_count = 0

        def flaky_fn():
            nonlocal call_count
            call_count += 1
            if call_count < 2:
                raise RetryableError("temporary")
            return "ok"

        orchestrator = RetryOrchestrator(max_retries=3, base_delay_sec=0.0)
        result = orchestrator.run(flaky_fn)
        assert result == "ok"
        assert call_count == 2


class TestRejectError:
    def test_not_retried_returned_immediately(self):
        call_count = 0

        def reject_fn():
            nonlocal call_count
            call_count += 1
            raise RejectError("min_notional")

        orchestrator = RetryOrchestrator(max_retries=3, base_delay_sec=0.0)
        with pytest.raises(RejectError):
            orchestrator.run(reject_fn)

        # Called exactly once — no retries
        assert call_count == 1

    def test_reject_reason_preserved(self):
        def reject_fn():
            raise RejectError("tick_lot")

        orchestrator = RetryOrchestrator(max_retries=3, base_delay_sec=0.0)
        with pytest.raises(RejectError) as exc_info:
            orchestrator.run(reject_fn)

        assert exc_info.value.reason == "tick_lot"


class TestRiskStopError:
    def test_activates_kill_switch_and_re_raises(self):
        kill_switch = MagicMock()

        def risk_fn():
            raise RiskStopError("drawdown exceeded")

        orchestrator = RetryOrchestrator(
            max_retries=3, base_delay_sec=0.0, kill_switch=kill_switch
        )
        with pytest.raises(RiskStopError):
            orchestrator.run(risk_fn)

        kill_switch.activate.assert_called_once()

    def test_kill_switch_none_does_not_crash(self):
        """If no kill_switch provided, RiskStopError still re-raises cleanly."""
        orchestrator = RetryOrchestrator(max_retries=3, base_delay_sec=0.0, kill_switch=None)

        with pytest.raises(RiskStopError):
            orchestrator.run(lambda: (_ for _ in ()).throw(RiskStopError("halt")))

    def test_not_retried(self):
        call_count = 0
        kill_switch = MagicMock()

        def risk_fn():
            nonlocal call_count
            call_count += 1
            raise RiskStopError("circuit break")

        orchestrator = RetryOrchestrator(
            max_retries=3, base_delay_sec=0.0, kill_switch=kill_switch
        )
        with pytest.raises(RiskStopError):
            orchestrator.run(risk_fn)

        assert call_count == 1


class TestRetryExponentialBackoff:
    def test_backoff_delays_applied(self):
        """Verify sleep is called with exponential delays on retry."""
        call_count = 0

        def failing_fn():
            nonlocal call_count
            call_count += 1
            raise RetryableError("timeout")

        orchestrator = RetryOrchestrator(max_retries=2, base_delay_sec=0.5)
        with patch("execution.retry.time.sleep") as mock_sleep:
            with pytest.raises(RetryableError):
                orchestrator.run(failing_fn)

        # Should sleep for attempt 0 → 0.5, attempt 1 → 1.0
        sleep_calls = [c.args[0] for c in mock_sleep.call_args_list]
        assert sleep_calls[0] == pytest.approx(0.5)
        assert sleep_calls[1] == pytest.approx(1.0)
