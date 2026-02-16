"""Unit tests for STRAT-003 Monte Carlo go-live gate (edge_model.monte_carlo_gate)."""

import pytest

from edge_model.monte_carlo_gate import monte_carlo_gate_passed


def test_monte_carlo_gate_passed_positive_ev():
    """Gate passes when 95th percentile EV > 0 (AC-04)."""
    assert monte_carlo_gate_passed(1.0) is True
    assert monte_carlo_gate_passed(0.01) is True


def test_monte_carlo_gate_passed_zero_or_negative_ev():
    """Gate fails when 95th percentile EV <= 0 (AC-06)."""
    assert monte_carlo_gate_passed(0.0) is False
    assert monte_carlo_gate_passed(-0.5) is False
