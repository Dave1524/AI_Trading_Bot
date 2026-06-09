"""SPEC-009 S5.1/S7 (Story 08): cost-adjusted net expectancy. Pure, no I/O (AC-13).

Verifies AC-04: slippage/fees/funding reduce net_ev_r vs gross_ev_r by the exact
bps->R conversion formula.
"""

import math

import pytest

from validation.cost_model import CostAdjustedExpectancy, NetExpectancyResult

# Trend archetype from SPEC-009 S7: 35% win, 3R win, 1R loss -> +0.40R gross EV.
_BASE = dict(win_rate=0.35, avg_win_r=3.0, avg_loss_r=1.0, stop_distance_pct=0.01)


def _compute(**overrides):
    params = dict(
        **_BASE,
        entry_slip_bps=0.0,
        stop_slip_bps=0.0,
        target_slip_bps=0.0,
        fee_bps=0.0,
        avg_funding_bps=0.0,
    )
    params.update(overrides)
    return CostAdjustedExpectancy.compute(**params)


def test_gross_ev_matches_spec_s7_formula():
    res = _compute()
    assert res.gross_ev_r == pytest.approx(0.35 * 3.0 - 0.65 * 1.0)  # +0.40R


def test_zero_costs_identity():
    """AC-04: with every cost 0, net_ev_r == gross_ev_r and cost_r == 0."""
    res = _compute()
    assert res.cost_r == 0.0
    assert res.net_ev_r == pytest.approx(res.gross_ev_r)


def test_costs_reduce_ev():
    """AC-04: any positive cost makes net_ev_r strictly less than gross_ev_r."""
    res = _compute(fee_bps=10.0, entry_slip_bps=1.0, stop_slip_bps=2.0, target_slip_bps=1.0, avg_funding_bps=3.0)
    assert res.cost_r > 0.0
    assert res.net_ev_r < res.gross_ev_r


def test_cost_r_units_formula():
    """AC-04: cost_r = total_cost_bps / 10_000 / stop_distance_pct (exact)."""
    res = _compute(fee_bps=10.0, entry_slip_bps=1.0, stop_slip_bps=2.0, target_slip_bps=1.0, avg_funding_bps=3.0)
    entry_cost_bps = 1.0 + 10.0
    exit_win_bps = 1.0 + 10.0 + 3.0
    exit_loss_bps = 2.0 + 10.0 + 3.0
    total_cost_bps = entry_cost_bps + (0.35 * exit_win_bps + 0.65 * exit_loss_bps)
    expected_cost_r = total_cost_bps / 10_000 / 0.01
    assert res.cost_r == pytest.approx(expected_cost_r)
    assert res.net_ev_r == pytest.approx(res.gross_ev_r - expected_cost_r)


def test_net_ev_positive_flag():
    pos = _compute()  # +0.40R, no costs
    assert pos.net_ev_positive is True
    # Huge costs flip it negative.
    neg = _compute(fee_bps=500.0)
    assert neg.net_ev_r < 0
    assert neg.net_ev_positive is False


def test_all_fields_finite():
    res = _compute(fee_bps=10.0, avg_funding_bps=3.0)
    for value in (res.gross_ev_r, res.cost_r, res.net_ev_r):
        assert math.isfinite(value)
    assert isinstance(res, NetExpectancyResult)


def test_nonpositive_stop_distance_raises():
    with pytest.raises(ValueError):
        _compute(stop_distance_pct=0.0)
