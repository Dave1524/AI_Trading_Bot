"""Unit tests for STRAT-003 break-even and EV validation (edge_model.break_even)."""

import pytest

from config.schema import CostModelConfig
from edge_model.break_even import p_break_even, ev_ok


def test_p_break_even_zero_cost():
    """p_break_even(c_bps=0) = 1/(1+payoff_fraction)."""
    assert p_break_even(0.0, 0.9) == pytest.approx(1.0 / 1.9)
    assert p_break_even(0.0, 0.9) == pytest.approx(0.5263, rel=0.001)


def test_p_break_even_boundary_values():
    """p_break_even at boundary cost values."""
    # c = 100 bps = 0.01 -> p_be = (1.01)/(1.9) ≈ 0.5316
    assert p_break_even(100.0, 0.9) == pytest.approx((1.0 + 0.01) / 1.9, rel=0.001)
    assert p_break_even(100.0, 0.9) == pytest.approx(0.5316, rel=0.001)


def test_p_break_even_increases_with_cost():
    """Higher cost -> higher break-even probability."""
    p0 = p_break_even(0.0, 0.9)
    p50 = p_break_even(50.0, 0.9)
    p200 = p_break_even(200.0, 0.9)
    assert p0 < p50 < p200


def test_ev_ok_true_when_above_break_even():
    """ev_ok returns True when probability > p_break_even."""
    cost_config = CostModelConfig(payoff_fraction=0.9)
    # p_be(0) ≈ 0.526
    assert ev_ok(0.60, 0.0, cost_config) is True
    assert ev_ok(0.53, 0.0, cost_config) is True
    assert ev_ok(0.54, 100.0, cost_config) is True


def test_ev_ok_false_when_below_or_at_break_even():
    """ev_ok returns False when probability <= p_break_even."""
    cost_config = CostModelConfig(payoff_fraction=0.9)
    assert ev_ok(0.50, 0.0, cost_config) is False
    assert ev_ok(0.526, 0.0, cost_config) is False  # at break-even -> not ok
    assert ev_ok(p_break_even(50.0, 0.9), 50.0, cost_config) is False


def test_ev_ok_uses_config_payoff_fraction():
    """ev_ok uses cost_config.payoff_fraction."""
    cost_config = CostModelConfig(payoff_fraction=0.8)
    p_be = p_break_even(0.0, 0.8)  # 1/1.8
    assert ev_ok(p_be + 0.01, 0.0, cost_config) is True
    assert ev_ok(p_be - 0.01, 0.0, cost_config) is False
