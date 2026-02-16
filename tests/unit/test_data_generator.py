"""Unit tests for learner data generator (SPEC-006 AC-03)."""

import pytest

from learner.data_generator import (
    BULL,
    BEAR,
    VOLATILE,
    REGIMES,
    generate_1m_bars,
    bars_to_binary_outcomes,
    outcomes_to_trade_logs,
)
from contracts import TradeOutcome


def test_generate_1m_bars_bull():
    bars = generate_1m_bars(100, regime=BULL, start_price=50000.0, seed=42)
    assert len(bars) == 100
    assert bars[0].open == 50000.0
    assert bars[-1].close > 0
    # Bull: expect upward drift
    assert bars[-1].close > bars[0].open * 0.9


def test_generate_1m_bars_deterministic():
    b1 = generate_1m_bars(50, regime=BEAR, seed=99)
    b2 = generate_1m_bars(50, regime=BEAR, seed=99)
    assert [x.close for x in b1] == [x.close for x in b2]


def test_bars_to_binary_outcomes():
    bars = generate_1m_bars(20, regime=BULL, seed=1)
    outcomes = bars_to_binary_outcomes(bars, direction="YES")
    assert len(outcomes) == 20
    for win, pnl in outcomes:
        assert isinstance(win, bool)
        assert pnl in (0.01, -0.01)


def test_outcomes_to_trade_logs():
    outcomes = [(True, 0.01), (False, -0.01)]
    logs = outcomes_to_trade_logs(outcomes)
    assert len(logs) == 2
    assert logs[0].outcome == TradeOutcome.WIN
    assert logs[1].outcome == TradeOutcome.LOSS
    assert logs[0].filled is True
