"""Unit tests for baseline backtester (SPEC-006 AC-03)."""

import pytest

from learner.baseline_backtester import run_baseline_backtest
from learner.data_generator import BULL, BEAR, VOLATILE


def test_run_baseline_backtest_returns_metrics():
    metrics = run_baseline_backtest(n_bars=300, seed=42)
    assert "n_trades" in metrics
    assert "win_rate" in metrics
    assert "total_pnl_pct" in metrics
    assert metrics["n_trades"] > 0
    assert 0 <= metrics["win_rate"] <= 1


def test_run_baseline_backtest_diverse_regimes():
    metrics = run_baseline_backtest(n_bars=600, regimes=(BULL, BEAR, VOLATILE), seed=123)
    assert metrics["n_trades"] >= 500
