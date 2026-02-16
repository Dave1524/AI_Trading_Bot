"""Unit tests for learner Monte Carlo runner (SPEC-006 FR-04)."""

import pytest

from contracts import TradeLog, TradeOutcome
from contracts.enums import OrderIntent
from learner.monte_carlo_runner import run_monte_carlo
from edge_model import monte_carlo_gate_passed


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


def test_run_monte_carlo_deterministic_seed():
    """Deterministic output for same seed."""
    logs = [_log(i % 2 == 0, 1700000000.0 + i) for i in range(50)]
    ev_mean1, ev_95_1, gate1 = run_monte_carlo(logs, n_sims=100, seed=42)
    ev_mean2, ev_95_2, gate2 = run_monte_carlo(logs, n_sims=100, seed=42)
    assert ev_mean1 == ev_mean2
    assert ev_95_1 == ev_95_2
    assert gate1 == gate2


def test_run_monte_carlo_1000_sims():
    """FR-04: 1000+ sims."""
    logs = [_log(True) for _ in range(30)] + [_log(False) for _ in range(20)]
    ev_mean, ev_95, gate = run_monte_carlo(logs, n_sims=1000, seed=99)
    assert isinstance(ev_mean, float)
    assert isinstance(ev_95, float)
    assert gate == monte_carlo_gate_passed(ev_95)


def test_run_monte_carlo_insufficient_logs():
    """Return (0, 0, False) when < 10 resolved trades."""
    logs = [_log(True) for _ in range(5)]
    ev_mean, ev_95, gate = run_monte_carlo(logs, n_sims=100)
    assert ev_mean == 0.0
    assert ev_95 == 0.0
    assert gate is False
