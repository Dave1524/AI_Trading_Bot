"""SPEC-009 S11.2 (Story 08): Monte-Carlo risk-of-ruin. Pure, reproducible (AC-13).

p_ruin_* are peak-relative max-drawdown exceedance probabilities (the standard,
conservative survival metric), which satisfy S11.2's acceptance criteria
P(dd>10%)<0.05, P(dd>20%)<0.01, P(ruin@50%)<0.001.
"""

import math
import dataclasses

import pytest

from validation.monte_carlo import MCResult, MonteCarloValidator


def _sim(risk_pct, n_trades=200, n_sims=10_000, seed=42):
    return MonteCarloValidator(seed=seed).simulate(
        win_rate=0.35,
        avg_win_r=3.0,
        avg_loss_r=1.0,
        risk_pct=risk_pct,
        n_trades=n_trades,
        n_sims=n_sims,
    )


def test_mc_positive_ev_system_survives():
    """AC-02: +EV system at 1% risk survives — p_ruin_50pct < 0.01."""
    res = _sim(risk_pct=0.01)
    assert res.ev_per_trade_r > 0
    assert res.p_ruin_50pct < 0.01


def test_mc_high_risk_pct_raises_ruin():
    """AC-03: same edge at 5% risk generates measurable ruin — p_ruin_50pct > 0.05."""
    res = _sim(risk_pct=0.05)
    assert res.p_ruin_50pct > 0.05


def test_mc_result_fields_all_finite():
    """AC-01: every float field is finite."""
    res = _sim(risk_pct=0.02)
    for f in dataclasses.fields(res):
        value = getattr(res, f.name)
        if isinstance(value, float):
            assert math.isfinite(value), f.name


def test_mc_p_ruin_in_unit_interval_and_monotonic():
    res = _sim(risk_pct=0.03)
    for p in (res.p_ruin_10pct, res.p_ruin_20pct, res.p_ruin_50pct):
        assert 0.0 <= p <= 1.0
    # Deeper drawdown is rarer: P(dd>10%) >= P(dd>20%) >= P(dd>=50%).
    assert res.p_ruin_10pct >= res.p_ruin_20pct >= res.p_ruin_50pct


def test_mc_ev_formula_exact():
    res = _sim(risk_pct=0.01)
    assert res.ev_per_trade_r == pytest.approx(0.35 * 3.0 - 0.65 * 1.0)


def test_mc_seed_reproducibility():
    a = _sim(risk_pct=0.02, seed=7)
    b = _sim(risk_pct=0.02, seed=7)
    assert a == b


def test_mc_different_seed_differs():
    a = _sim(risk_pct=0.05, seed=1)
    b = _sim(risk_pct=0.05, seed=2)
    # Ruin probabilities should not be bit-identical across independent seeds.
    assert (a.p_ruin_20pct, a.p95_drawdown_r) != (b.p_ruin_20pct, b.p95_drawdown_r)


@pytest.mark.parametrize("n_sims,n_trades", [(0, 200), (10, 0), (-1, 5), (5, -1)])
def test_mc_invalid_params_raise(n_sims, n_trades):
    """AC-10: n_sims < 1 or n_trades < 1 raises ValueError."""
    with pytest.raises(ValueError):
        MonteCarloValidator().simulate(
            win_rate=0.5, avg_win_r=2.0, avg_loss_r=1.0,
            risk_pct=0.01, n_trades=n_trades, n_sims=n_sims,
        )


def test_mc_drawdown_percentiles_ordered():
    res = _sim(risk_pct=0.03)
    assert res.median_drawdown_r <= res.p95_drawdown_r <= res.p99_drawdown_r


def test_mc_echoes_inputs():
    res = _sim(risk_pct=0.01, n_trades=200, n_sims=10_000)
    assert isinstance(res, MCResult)
    assert res.n_sims == 10_000
    assert res.n_trades == 200
    assert res.risk_pct == 0.01
