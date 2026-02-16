"""Unit tests for learner circuit breaker (SPEC-006 AC-06)."""

import pytest

from contracts import TradeLog, TradeOutcome
from contracts.enums import OrderIntent
from config.schema import GlobalConfig, LearningConfig
from learner.circuit_breaker import circuit_breaker_triggered, should_revert


def _log(win: bool, ts: float = 1700000000.0) -> TradeLog:
    return TradeLog(
        market_id="m1",
        direction="YES",
        size=10.0,
        outcome=TradeOutcome.WIN if win else TradeOutcome.LOSS,
        pnl_pct=0.01 if win else -0.01,
        timestamp_placed=ts,
        expected_cost_bps=50.0,
        realized_cost_bps=50.0,
        order_intent=OrderIntent.MAKER_LIMIT,
        filled=True,
        timestamp_fill=ts + 5,
    )


@pytest.fixture
def config():
    cfg = GlobalConfig()
    cfg.learning = LearningConfig(circuit_breaker_win_rate_drop_pct=0.10)
    return cfg


def test_circuit_breaker_triggered_win_rate_drop(config):
    """AC-06: Win rate drop >= 10% triggers."""
    assert circuit_breaker_triggered(0.40, 0.53, config) is True   # drop 13%
    assert circuit_breaker_triggered(0.42, 0.53, config) is True   # drop 11%
    assert circuit_breaker_triggered(0.44, 0.53, config) is False  # drop 9% < 10%


def test_should_revert_triggers(config):
    """Regime simulation: win-rate drop > 10% -> revert."""
    # 20% win rate (80% loss) vs baseline 53%
    logs = [_log(True) for _ in range(20)] + [_log(False) for _ in range(80)]
    assert should_revert(logs, 0.53, config) is True


def test_should_revert_insufficient_trades(config):
    """No revert with < 20 trades."""
    logs = [_log(False) for _ in range(10)]
    assert should_revert(logs, 0.53, config) is False
