"""Unit tests for the perps liquidation- and funding-aware guard (SPEC-009 S6).

Pure synthetic inputs — no Redis, no I/O. Covers the liquidation-price formula
(LONG/SHORT, ValueError on bad inputs), the liquidation-buffer gate
(satisfied / violated / unknown), the advisory funding-bias check
(low / high / zero / absent), and the ``HLRiskLimits.check_perps_guards``
bundle (features-unavailable, all-pass, liquidation-fail, gate_error).

Authority: SPEC-009 S6 + the Story-05 RESOLVED FACTS — both OVERRIDE the brief
body where they diverge on formulas/defaults/scope.

Liquidation (S6.1):
    LONG:  liq_px = entry * (1 - 1/leverage + mmr)
    SHORT: liq_px = entry * (1 + 1/leverage - mmr)
Buffer gate: reject when |entry - liq| < liq_buffer_mult * |entry - stop|.
Funding (S6.2, ADVISORY): est_cost_usd = |funding_rate| / 8 * hold_hours * notional;
    initial_r_usd = |entry - stop| * size_units; headwind when cost/R > funding_r_threshold.
"""

from __future__ import annotations

import pytest

from domain.types import Side
from risk.hl_limits import HLRiskLimits, RiskDecision
from risk.hl_perps_guard import (
    FundingDecision,
    check_funding_bias,
    check_liquidation_buffer,
    compute_liquidation_price,
)

# ---------------------------------------------------------------------------
# compute_liquidation_price
# ---------------------------------------------------------------------------


def test_liq_price_long_below_entry() -> None:
    """LONG 10x, mmr=0.005 → liq = 50000 * (1 - 0.1 + 0.005) = 45250."""
    liq = compute_liquidation_price(50_000.0, Side.LONG, leverage=10.0, maintenance_margin_rate=0.005)
    assert liq == pytest.approx(45_250.0)
    assert liq < 50_000.0


def test_liq_price_short_above_entry() -> None:
    """SHORT 10x, mmr=0.005 → liq = 50000 * (1 + 0.1 - 0.005) = 54750."""
    liq = compute_liquidation_price(50_000.0, Side.SHORT, leverage=10.0, maintenance_margin_rate=0.005)
    assert liq == pytest.approx(54_750.0)
    assert liq > 50_000.0


def test_liq_price_raises_on_zero_leverage() -> None:
    with pytest.raises(ValueError):
        compute_liquidation_price(50_000.0, Side.LONG, leverage=0.0, maintenance_margin_rate=0.005)


def test_liq_price_raises_on_negative_leverage() -> None:
    with pytest.raises(ValueError):
        compute_liquidation_price(50_000.0, Side.LONG, leverage=-5.0, maintenance_margin_rate=0.005)


def test_liq_price_raises_on_negative_mmr() -> None:
    with pytest.raises(ValueError):
        compute_liquidation_price(50_000.0, Side.LONG, leverage=10.0, maintenance_margin_rate=-0.01)


def test_liq_price_raises_on_mmr_ge_one() -> None:
    with pytest.raises(ValueError):
        compute_liquidation_price(50_000.0, Side.LONG, leverage=10.0, maintenance_margin_rate=1.0)


# ---------------------------------------------------------------------------
# check_liquidation_buffer
# ---------------------------------------------------------------------------


def test_buffer_satisfied_returns_ok() -> None:
    """ratio = liq_distance / stop_distance = 4750 / 1000 = 4.75 >= 2.5 → ok."""
    decision = check_liquidation_buffer(
        entry_px=50_000.0, stop_px=49_000.0, liq_px=45_250.0, side=Side.LONG, liq_buffer_mult=2.5
    )
    assert isinstance(decision, RiskDecision)
    assert decision.approved is True
    assert decision.reason == "ok"


def test_buffer_violated_returns_too_close() -> None:
    """liq_distance = 1500, stop_distance = 1000 → ratio 1.5 < 2.5 → reject."""
    decision = check_liquidation_buffer(
        entry_px=50_000.0, stop_px=49_000.0, liq_px=48_500.0, side=Side.LONG, liq_buffer_mult=2.5
    )
    assert decision.approved is False
    assert decision.reason == "liquidation_too_close"


def test_buffer_none_liq_px_returns_unknown() -> None:
    decision = check_liquidation_buffer(
        entry_px=50_000.0, stop_px=49_000.0, liq_px=None, side=Side.LONG, liq_buffer_mult=2.5
    )
    assert decision.approved is False
    assert decision.reason == "liquidation_unknown"


def test_buffer_satisfied_short_side() -> None:
    """SHORT: liq above entry; liq_distance 4750 vs stop_distance 1000 → ok."""
    decision = check_liquidation_buffer(
        entry_px=50_000.0, stop_px=51_000.0, liq_px=54_750.0, side=Side.SHORT, liq_buffer_mult=2.5
    )
    assert decision.approved is True
    assert decision.reason == "ok"


# ---------------------------------------------------------------------------
# check_funding_bias  (ADVISORY — never blocks)
# ---------------------------------------------------------------------------


def test_funding_low_no_headwind() -> None:
    """Tiny 8h rate over a short hold → cost is a small fraction of R → no headwind."""
    decision = check_funding_bias(
        funding_rate=0.0001,
        hold_hours=4.0,
        entry_px=50_000.0,
        stop_px=49_000.0,
        size_units=0.1,
        notional_usd=5_000.0,
        funding_r_threshold=0.20,
    )
    assert isinstance(decision, FundingDecision)
    assert decision.funding_headwind is False
    assert decision.estimated_funding_cost_usd == pytest.approx(0.0001 / 8 * 4.0 * 5_000.0)


def test_funding_high_headwind_flagged() -> None:
    """Large 8h rate over a long hold → cost exceeds 20% of R → headwind flagged."""
    decision = check_funding_bias(
        funding_rate=0.01,
        hold_hours=24.0,
        entry_px=50_000.0,
        stop_px=49_900.0,
        size_units=0.1,
        notional_usd=5_000.0,
        funding_r_threshold=0.20,
    )
    assert decision.funding_headwind is True
    # initial_r_usd = |50000-49900| * 0.1 = 10.0; cost = 0.01/8*24*5000 = 150.0; ratio = 15.0
    assert decision.initial_r_usd == pytest.approx(10.0)
    assert decision.estimated_funding_cost_usd == pytest.approx(150.0)


def test_funding_zero_rate_no_headwind() -> None:
    decision = check_funding_bias(
        funding_rate=0.0,
        hold_hours=24.0,
        entry_px=50_000.0,
        stop_px=49_000.0,
        size_units=0.1,
        notional_usd=5_000.0,
        funding_r_threshold=0.20,
    )
    assert decision.estimated_funding_cost_usd == pytest.approx(0.0)
    assert decision.funding_headwind is False


def test_funding_zero_initial_r_no_headwind() -> None:
    """Degenerate R (entry == stop) must not divide-by-zero; advisory stays False."""
    decision = check_funding_bias(
        funding_rate=0.01,
        hold_hours=24.0,
        entry_px=50_000.0,
        stop_px=50_000.0,
        size_units=0.1,
        notional_usd=5_000.0,
        funding_r_threshold=0.20,
    )
    assert decision.initial_r_usd == pytest.approx(0.0)
    assert decision.funding_headwind is False


# ---------------------------------------------------------------------------
# HLRiskLimits.check_perps_guards
# ---------------------------------------------------------------------------


def _features(funding_rate: float = 0.0001) -> dict:
    return {"funding_rate": funding_rate, "mark_px": 50_000.0, "symbol": "BTC"}


def test_perps_guards_features_none_unavailable() -> None:
    limits = HLRiskLimits({})
    decision = limits.check_perps_guards(
        entry_px=50_000.0, stop_px=49_000.0, size_usd=5_000.0, capital_usd=10_000.0,
        side=Side.LONG, features=None,
    )
    assert decision.approved is False
    assert decision.reason == "features_unavailable"


def test_perps_guards_empty_features_unavailable() -> None:
    limits = HLRiskLimits({})
    decision = limits.check_perps_guards(
        entry_px=50_000.0, stop_px=49_000.0, size_usd=5_000.0, capital_usd=10_000.0,
        side=Side.LONG, features={},
    )
    assert decision.approved is False
    assert decision.reason == "features_unavailable"


def test_perps_guards_all_pass_ok() -> None:
    """leverage = size/capital = 5000/10000 = 0.5 → liq very far → buffer easily met."""
    limits = HLRiskLimits({})
    decision = limits.check_perps_guards(
        entry_px=50_000.0, stop_px=49_000.0, size_usd=5_000.0, capital_usd=10_000.0,
        side=Side.LONG, features=_features(),
    )
    assert decision.approved is True
    assert decision.reason == "ok"


def test_perps_guards_liquidation_fail_too_close() -> None:
    """High leverage (size >> capital) pulls liq close to entry → buffer violated."""
    limits = HLRiskLimits({})
    decision = limits.check_perps_guards(
        entry_px=50_000.0, stop_px=49_000.0, size_usd=500_000.0, capital_usd=10_000.0,
        side=Side.LONG, features=_features(),
    )
    assert decision.approved is False
    assert decision.reason == "liquidation_too_close"


def test_perps_guards_passes_with_funding_absent() -> None:
    """funding_rate missing from features → treated as 0.0; still approves on liq gate."""
    limits = HLRiskLimits({})
    features = {"mark_px": 50_000.0, "symbol": "BTC"}
    decision = limits.check_perps_guards(
        entry_px=50_000.0, stop_px=49_000.0, size_usd=5_000.0, capital_usd=10_000.0,
        side=Side.LONG, features=features,
    )
    assert decision.approved is True
    assert decision.reason == "ok"


def test_perps_guards_gate_error_on_bad_capital() -> None:
    """capital_usd=0 makes the leverage proxy explode → catch-all fail-closed."""
    limits = HLRiskLimits({})
    decision = limits.check_perps_guards(
        entry_px=50_000.0, stop_px=49_000.0, size_usd=5_000.0, capital_usd=0.0,
        side=Side.LONG, features=_features(),
    )
    assert decision.approved is False
    assert decision.reason == "gate_error"


def test_perps_guards_never_raises_on_nan() -> None:
    """A NaN input must be swallowed into a fail-closed gate_error, never raised."""
    limits = HLRiskLimits({})
    decision = limits.check_perps_guards(
        entry_px=float("nan"), stop_px=49_000.0, size_usd=5_000.0, capital_usd=10_000.0,
        side=Side.LONG, features=_features(),
    )
    assert decision.approved is False
    assert decision.reason in {"gate_error", "liquidation_too_close", "liquidation_unknown"}


def test_perps_guards_uses_config_buffer_mult() -> None:
    """A very strict liq_buffer_mult should reject a position the default would pass."""
    strict = HLRiskLimits({"liq_buffer_mult": 1_000.0})
    decision = strict.check_perps_guards(
        entry_px=50_000.0, stop_px=49_000.0, size_usd=5_000.0, capital_usd=10_000.0,
        side=Side.LONG, features=_features(),
    )
    assert decision.approved is False
    assert decision.reason == "liquidation_too_close"


# ---------------------------------------------------------------------------
# Config plumbing
# ---------------------------------------------------------------------------


def test_hlrisklimits_parses_perps_config_defaults() -> None:
    limits = HLRiskLimits({})
    assert limits._liq_buffer_mult == pytest.approx(2.5)
    assert limits._funding_r_threshold == pytest.approx(0.20)
    assert limits._maintenance_margin_rate == pytest.approx(0.005)


def test_hlrisklimits_parses_perps_config_overrides() -> None:
    limits = HLRiskLimits(
        {"liq_buffer_mult": 3.0, "funding_r_threshold": 0.15, "maintenance_margin_rate": 0.01}
    )
    assert limits._liq_buffer_mult == pytest.approx(3.0)
    assert limits._funding_r_threshold == pytest.approx(0.15)
    assert limits._maintenance_margin_rate == pytest.approx(0.01)


def test_default_hl_risk_config_carries_perps_keys() -> None:
    from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG

    assert DEFAULT_HL_RISK_CONFIG["liq_buffer_mult"] == pytest.approx(2.5)
    assert DEFAULT_HL_RISK_CONFIG["funding_r_threshold"] == pytest.approx(0.20)
    assert DEFAULT_HL_RISK_CONFIG["maintenance_margin_rate"] == pytest.approx(0.005)
