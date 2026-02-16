"""Unit tests for risk loss limits (daily, consecutive, drawdown)."""

import pytest

from contracts import TradeLog
from contracts.enums import OrderIntent, TradeOutcome
from risk.loss_limits import (
    consecutive_loss_cooldown_active,
    consecutive_loss_count,
    daily_loss_exceeded,
    daily_loss_pct,
    drawdown_24h_pct,
    drawdown_exceeded,
)


def _trade(market_id: str, outcome: TradeOutcome, pnl: float, ts: float) -> TradeLog:
    return TradeLog(
        market_id=market_id,
        direction="YES",
        size=10.0,
        outcome=outcome,
        pnl_pct=pnl,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts,
    )


class TestDailyLossPct:
    def test_empty_returns_zero(self):
        assert daily_loss_pct([]) == 0.0

    def test_sum_pnl(self):
        logs = [
            _trade("m1", TradeOutcome.WIN, 0.01, 100.0),
            _trade("m2", TradeOutcome.LOSS, -0.02, 101.0),
        ]
        assert daily_loss_pct(logs) == pytest.approx(-0.01)


class TestDailyLossExceeded:
    def test_below_cap_returns_false(self):
        logs = [_trade("m1", TradeOutcome.LOSS, -0.01, 100.0)]
        assert daily_loss_exceeded(logs, daily_loss_cap_pct=0.03) is False

    def test_at_cap_returns_true(self):
        logs = [_trade("m1", TradeOutcome.LOSS, -0.03, 100.0)]
        assert daily_loss_exceeded(logs, daily_loss_cap_pct=0.03) is True

    def test_above_cap_returns_true(self):
        logs = [_trade("m1", TradeOutcome.LOSS, -0.05, 100.0)]
        assert daily_loss_exceeded(logs, daily_loss_cap_pct=0.03) is True


class TestConsecutiveLossCount:
    def test_empty_returns_zero(self):
        assert consecutive_loss_count([]) == 0

    def test_trailing_losses_newest_first(self):
        logs = [
            _trade("m3", TradeOutcome.LOSS, -0.01, 103.0),
            _trade("m2", TradeOutcome.LOSS, -0.01, 102.0),
            _trade("m1", TradeOutcome.WIN, 0.01, 101.0),
        ]
        assert consecutive_loss_count(logs) == 2

    def test_all_losses(self):
        logs = [
            _trade("m3", TradeOutcome.LOSS, -0.01, 103.0),
            _trade("m2", TradeOutcome.LOSS, -0.01, 102.0),
            _trade("m1", TradeOutcome.LOSS, -0.01, 101.0),
        ]
        assert consecutive_loss_count(logs) == 3


class TestConsecutiveLossCooldownActive:
    def test_fewer_than_threshold_returns_false(self):
        logs = [
            _trade("m2", TradeOutcome.LOSS, -0.01, 102.0),
            _trade("m1", TradeOutcome.LOSS, -0.01, 101.0),
        ]
        assert consecutive_loss_cooldown_active(logs, threshold_count=5) is False

    def test_at_threshold_returns_true(self):
        logs = [_trade(f"m{i}", TradeOutcome.LOSS, -0.01, 100.0 + i) for i in range(5)]
        logs.reverse()
        assert consecutive_loss_cooldown_active(logs, threshold_count=5) is True


class TestDrawdown24hPct:
    def test_no_loss_returns_zero(self):
        logs = [_trade("m1", TradeOutcome.WIN, 0.02, 100.0)]
        assert drawdown_24h_pct(logs) == 0.0

    def test_loss_returns_positive(self):
        logs = [_trade("m1", TradeOutcome.LOSS, -0.05, 100.0)]
        assert drawdown_24h_pct(logs) == 0.05


class TestDrawdownExceeded:
    def test_below_breaker_returns_false(self):
        logs = [_trade("m1", TradeOutcome.LOSS, -0.03, 100.0)]
        assert drawdown_exceeded(logs, drawdown_circuit_breaker=0.05) is False

    def test_above_breaker_returns_true(self):
        logs = [_trade("m1", TradeOutcome.LOSS, -0.06, 100.0)]
        assert drawdown_exceeded(logs, drawdown_circuit_breaker=0.05) is True
