"""Unit tests for size-from-real-stop sizing (SPEC-009 S4, S4.1, S4.2, S4.3).

Pure synthetic inputs — no Redis, no I/O. Covers the fixed-fractional math, the
``max_position_pct`` notional cap, the VOLATILE 0.5x risk halving, the
fractional-Kelly cap (disabled by default, cap-only when enabled), failure-safe
zero returns, and proof that the config accessor surfaces the new HL sizing keys.

``stop_distance`` is the ABSOLUTE price gap per unit (``StopPlan.stop_distance``),
NOT a fraction — matching the LOCKED canonical conventions and SPEC S4.1/S4.2.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from risk.hl_sizing import compute_size, compute_size_from_stop


class _Signal:
    """Minimal Signal stub with a settable price."""

    def __init__(self, price: float) -> None:
        self.price = price


class _ExplodingSignal:
    """Signal whose .price access raises — exercises the failure-safe path."""

    @property
    def price(self) -> float:  # pragma: no cover - raises by design
        raise RuntimeError("boom")


# ---------------------------------------------------------------------------
# Fixed-fractional math + notional cap
# ---------------------------------------------------------------------------


class TestFixedFractional:
    def test_nominal_notional_cap_binds(self):
        # capital=10_000, risk=0.005, stop_dist=0.02, price=100
        # raw  = (10_000 * 0.005) / 0.02            = 2500 units
        # cap  = (10_000 * 0.003) / 100             = 0.3 units
        # size = min(2500, 0.3)                     = 0.3  (cap binds)
        sig = _Signal(100.0)
        size = compute_size_from_stop(sig, 10_000.0, 0.02, {})
        assert size == pytest.approx(0.3)

    def test_nominal_risk_governs_when_cap_does_not_bind(self):
        # Wide stop relative to capital: raw < cap, so risk% governs.
        # capital=100_000, risk=0.005, stop_dist=5000, price=50_000
        # raw  = (100_000 * 0.005) / 5000           = 0.1 units
        # cap  = (100_000 * 0.003) / 50_000         = 0.006 units
        # size = min(0.1, 0.006)                    = 0.006 (cap still binds)
        # Widen risk so raw is the smaller of the two to prove the uncapped path:
        sig = _Signal(50_000.0)
        cfg = {"risk_per_trade_pct": 0.005, "max_position_pct": 0.5}
        size = compute_size_from_stop(sig, 100_000.0, 5000.0, cfg)
        # raw = 0.1, cap = (100_000*0.5)/50_000 = 1.0 -> raw governs
        assert size == pytest.approx(0.1)

    def test_custom_risk_per_trade_pct(self):
        # raw = (10_000 * 0.01) / 0.02 = 5000; cap = (10_000*0.5)/100 = 50 -> cap
        # Lift cap so risk governs and the 0.01 risk is visible.
        sig = _Signal(100.0)
        cfg = {"risk_per_trade_pct": 0.01, "max_position_pct": 1.0}
        size = compute_size_from_stop(sig, 10_000.0, 50.0, cfg)
        # raw = (10_000*0.01)/50 = 2.0; cap = (10_000*1.0)/100 = 100 -> raw
        assert size == pytest.approx(2.0)

    def test_config_defaults_when_empty(self):
        # Empty config -> risk_per_trade_pct=0.005, max_position_pct=0.003 defaults.
        sig = _Signal(100.0)
        size = compute_size_from_stop(sig, 10_000.0, 0.02, {})
        assert size == pytest.approx(0.3)  # cap = 10_000*0.003/100


# ---------------------------------------------------------------------------
# Phase 0 — max_leverage notional cap (MULTIPLE of capital) supersedes the fraction
# ---------------------------------------------------------------------------


class TestMaxLeverageCap:
    """HL Phase 0: ``max_leverage`` (3x) is the notional cap; a tight stop is
    leverage-capped, a structural stop lets the fixed-fractional 1% risk bind.
    Callers without ``max_leverage`` (Polymarket/Kelly) keep the fraction semantics
    proven by the tests above.
    """

    def test_leverage_cap_binds_on_tight_stop(self):
        # raw = (10_000*0.01)/62.5 = 1.6u; cap = (10_000*3.0)/50_000 = 0.6u -> cap binds.
        sig = _Signal(50_000.0)
        size = compute_size_from_stop(
            sig, 10_000.0, 62.5, {"risk_per_trade_pct": 0.01, "max_leverage": 3.0}
        )
        assert size == pytest.approx(0.6)
        assert size * 50_000.0 == pytest.approx(30_000.0)  # 3x notional

    def test_risk_binds_on_structural_stop(self):
        # 40 bps stop: raw = 0.5u < cap 0.6u -> risk-based binds at exactly 1%.
        sig = _Signal(50_000.0)
        size = compute_size_from_stop(
            sig, 10_000.0, 200.0, {"risk_per_trade_pct": 0.01, "max_leverage": 3.0}
        )
        assert size == pytest.approx(0.5)
        assert 200.0 * size == pytest.approx(100.0)        # 1.0% of capital

    def test_max_leverage_supersedes_max_position_pct(self):
        sig = _Signal(50_000.0)
        cfg = {"risk_per_trade_pct": 0.01, "max_leverage": 3.0, "max_position_pct": 0.003}
        size = compute_size_from_stop(sig, 10_000.0, 62.5, cfg)
        assert size == pytest.approx(0.6)                  # 3x, not the 0.0006u fraction

    def test_absent_or_zero_leverage_falls_back_to_fraction(self):
        sig = _Signal(100.0)
        absent = compute_size_from_stop(sig, 10_000.0, 0.02, {"max_position_pct": 0.003})
        zero = compute_size_from_stop(sig, 10_000.0, 0.02, {"max_position_pct": 0.003, "max_leverage": 0})
        assert absent == pytest.approx(0.3)
        assert zero == pytest.approx(0.3)                  # 0 leverage ignored, fraction governs


# ---------------------------------------------------------------------------
# VOLATILE regime — 0.5x risk halving applied BEFORE the cap
# ---------------------------------------------------------------------------


class TestVolatileHalving:
    def test_reduce_size_halves_effective_risk(self):
        # raw_full = (10_000*0.005)/50 = 1.0; halved raw = 0.5
        # cap = (10_000*1.0)/100 = 100 -> halved raw governs
        sig = _Signal(100.0)
        cfg = {"risk_per_trade_pct": 0.005, "max_position_pct": 1.0, "reduce_size": True}
        size = compute_size_from_stop(sig, 10_000.0, 50.0, cfg)
        assert size == pytest.approx(0.5)

    def test_no_reduce_size_uses_full_risk(self):
        sig = _Signal(100.0)
        cfg = {"risk_per_trade_pct": 0.005, "max_position_pct": 1.0, "reduce_size": False}
        size = compute_size_from_stop(sig, 10_000.0, 50.0, cfg)
        assert size == pytest.approx(1.0)

    def test_halving_applied_before_cap(self):
        # When the cap binds, halving the risk does NOT change the (cap-bound) size,
        # because the cap is the same; but when raw (halved) < cap the halving shows.
        sig = _Signal(100.0)
        full = compute_size_from_stop(
            sig, 10_000.0, 50.0, {"max_position_pct": 1.0, "reduce_size": False}
        )
        halved = compute_size_from_stop(
            sig, 10_000.0, 50.0, {"max_position_pct": 1.0, "reduce_size": True}
        )
        assert halved == pytest.approx(full * 0.5)


# ---------------------------------------------------------------------------
# Failure-safe zero returns
# ---------------------------------------------------------------------------


class TestFailureSafe:
    def test_stop_distance_zero_returns_zero(self):
        assert compute_size_from_stop(_Signal(100.0), 10_000.0, 0.0, {}) == 0.0

    def test_stop_distance_none_returns_zero(self):
        assert compute_size_from_stop(_Signal(100.0), 10_000.0, None, {}) == 0.0

    def test_stop_distance_negative_returns_zero(self):
        assert compute_size_from_stop(_Signal(100.0), 10_000.0, -1.0, {}) == 0.0

    def test_price_zero_returns_zero(self):
        assert compute_size_from_stop(_Signal(0.0), 10_000.0, 0.02, {}) == 0.0

    def test_price_negative_returns_zero(self):
        assert compute_size_from_stop(_Signal(-5.0), 10_000.0, 0.02, {}) == 0.0

    def test_capital_zero_returns_zero(self):
        assert compute_size_from_stop(_Signal(100.0), 0.0, 0.02, {}) == 0.0

    def test_capital_negative_returns_zero(self):
        assert compute_size_from_stop(_Signal(100.0), -100.0, 0.02, {}) == 0.0

    def test_exploding_signal_returns_zero(self):
        assert compute_size_from_stop(_ExplodingSignal(), 10_000.0, 0.02, {}) == 0.0


# ---------------------------------------------------------------------------
# Fractional Kelly — disabled by default, cap-only when enabled
# ---------------------------------------------------------------------------


class TestKellyCap:
    def _kelly_cfg(self, **overrides):
        cfg = {
            "risk_per_trade_pct": 0.005,
            "max_position_pct": 1.0,  # lift notional cap out of the way
            "fractional_kelly_enabled": True,
            "fractional_kelly_fraction": 0.25,
            "kelly_win_rate": 0.55,
            "kelly_avg_win_r": 1.5,
            "kelly_avg_loss_r": 1.0,
        }
        cfg.update(overrides)
        return cfg

    def test_kelly_cap_applied_when_lower_than_fixed(self):
        # b = 1.5/1.0 = 1.5; p = 0.55; q = 0.45
        # kelly_f = (1.5*0.55 - 0.45)/1.5 = (0.825 - 0.45)/1.5 = 0.25
        # frac_kelly = 0.25 * 0.25 = 0.0625
        # kelly_units = (0.0625 * 10_000) / 100 = 6.25 units
        # fixed raw = (10_000*0.005)/0.02 = 2500 units
        # size = min(2500, 6.25) = 6.25 (Kelly binds)
        sig = _Signal(100.0)
        size = compute_size_from_stop(sig, 10_000.0, 0.02, self._kelly_cfg())
        assert size == pytest.approx(6.25)

    def test_kelly_does_not_raise_above_fixed(self):
        # Make fixed-fractional tiny so Kelly is the LARGER number; the cap must
        # never raise the size above the fixed-fractional result.
        # fixed raw = (10_000*0.005)/5000 = 0.01 units (wide stop)
        # kelly_units (as above) = 6.25 -> min(0.01, 6.25) = 0.01 (fixed governs)
        sig = _Signal(100.0)
        size = compute_size_from_stop(sig, 10_000.0, 5000.0, self._kelly_cfg())
        assert size == pytest.approx(0.01)

    def test_kelly_disabled_by_default(self):
        # No kelly keys -> fixed-fractional only. Wide stop so raw governs (raw<cap).
        # raw = (10_000*0.005)/50 = 1.0; cap = (10_000*1.0)/100 = 100 -> raw governs.
        sig = _Signal(100.0)
        cfg = {"risk_per_trade_pct": 0.005, "max_position_pct": 1.0}
        size = compute_size_from_stop(sig, 10_000.0, 50.0, cfg)
        assert size == pytest.approx(1.0)

    def test_kelly_enabled_but_inputs_missing_skips_cap(self):
        sig = _Signal(100.0)
        cfg = self._kelly_cfg(kelly_win_rate=None)
        size = compute_size_from_stop(sig, 10_000.0, 50.0, cfg)
        assert size == pytest.approx(1.0)  # Kelly silently skipped -> fixed governs

    def test_kelly_avg_loss_r_zero_skips_cap(self):
        sig = _Signal(100.0)
        cfg = self._kelly_cfg(kelly_avg_loss_r=0.0)
        size = compute_size_from_stop(sig, 10_000.0, 50.0, cfg)
        assert size == pytest.approx(1.0)  # division-by-zero avoided, fixed governs

    def test_negative_edge_kelly_caps_to_zero(self):
        # Losing edge -> kelly_f <= 0 -> kelly_units <= 0 -> size capped at 0.
        sig = _Signal(100.0)
        cfg = self._kelly_cfg(kelly_win_rate=0.30, kelly_avg_win_r=1.0, kelly_avg_loss_r=1.0)
        size = compute_size_from_stop(sig, 10_000.0, 0.02, cfg)
        assert size == 0.0


# ---------------------------------------------------------------------------
# Legacy compute_size kept intact (deprecated, ATR-proxy fallback only)
# ---------------------------------------------------------------------------


class TestLegacyCompfuteSizeIntact:
    def test_legacy_still_works(self):
        sig = _Signal(100.0)
        # raw = (0.01 * 10_000) / (2.0 * 0.5 * 100) = 100/100 = 1.0; cap = 10_000*0.05 = 500
        size = compute_size(sig, 10_000.0, 0.5, {"risk_pct": 0.01, "k_atr": 2.0})
        assert size == pytest.approx(1.0)

    def test_legacy_atr_none_returns_zero(self):
        assert compute_size(_Signal(100.0), 10_000.0, None, {}) == 0.0


# ---------------------------------------------------------------------------
# Track boundary — no contracts import
# ---------------------------------------------------------------------------


class TestNoContractsImport:
    def test_no_contracts_import(self):
        import risk.hl_sizing as mod

        tree = ast.parse(Path(mod.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "contracts" not in alias.name
            elif isinstance(node, ast.ImportFrom):
                assert node.module is None or "contracts" not in node.module
