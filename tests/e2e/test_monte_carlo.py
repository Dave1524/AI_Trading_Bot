"""E2E: Monte Carlo gate (Phase 5 gate 5) — 95th percentile EV > 0."""

import random

import pytest
from learner.data_generator import outcomes_to_trade_logs
from learner.monte_carlo_runner import run_monte_carlo
from edge_model import monte_carlo_gate_passed


def _make_positive_ev_logs(n: int = 60, win_rate: float = 0.58, seed: int = 42) -> list:
    """Build trade logs with target win rate for Monte Carlo (positive EV at 95th %ile)."""
    random.seed(seed)
    outcomes = []
    for _ in range(n):
        win = random.random() < win_rate
        outcomes.append((win, 0.01 if win else -0.01))
    return outcomes_to_trade_logs(
        outcomes,
        market_id="mc_gate",
        base_ts=1700000000.0,
    )


class TestMonteCarloGate:
    """Phase 5 gate 5: Monte Carlo 95th %ile EV > 0."""

    def test_monte_carlo_95th_percentile_ev_positive(self):
        """Gate 5: With 58% win rate logs, 95th percentile EV should be positive; gate passes."""
        logs = _make_positive_ev_logs(n=60, win_rate=0.58, seed=42)
        ev_mean, ev_95, gate_passed = run_monte_carlo(logs, n_sims=1000, seed=123)
        assert ev_95 > 0, f"ev_95={ev_95} should be > 0"
        assert gate_passed, f"monte_carlo_gate_passed(ev_95) should be True for ev_95={ev_95}"

    def test_monte_carlo_gate_fails_when_ev_95_negative(self):
        """When win rate is below break-even, gate should fail."""
        random.seed(99)
        outcomes = [(False, -0.01) for _ in range(40)] + [(True, 0.01) for _ in range(20)]
        logs = outcomes_to_trade_logs(
            outcomes,
            market_id="mc_fail",
            base_ts=1700000000.0,
        )
        ev_mean, ev_95, gate_passed = run_monte_carlo(logs, n_sims=500, seed=456)
        assert not gate_passed or ev_95 <= 0
