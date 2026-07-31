"""Unit tests for the take-profit target planner (SPEC-009 S5, S5.1, S5.2, S5.3, S7).

Pure synthetic inputs — no Redis, no contracts. Covers:
- the minimum-R target floor (target_1 = entry +/- min_r * stop_distance),
- the NET-OF-COSTS expectancy gate that REPLACES the old 2:1 reward:risk rule
  (reject when net_target_r < min_net_r),
- funding/slippage cost derivation from features (funding_rate, spread_bps),
- breakeven + time-stop config surfacing,
- target_plan populating exit_rules.targets/partials via build_context_from_signal.

The net-of-costs screen is size-independent: gross target, initial R, fees,
slippage and funding all scale linearly with size, so the per-R math is
expressed purely in price-space (entry_px, stop_distance, bps, funding_rate).
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from exits.stop_engine import StopPlan
from exits.target_planner import TargetPlan, compute_target_plan
from pre_trade.context import build_context_from_signal

ENTRY = 100.0
STOP_DISTANCE = 2.0  # 1R = 2.0 price units


def _stop_plan(side: str, regime: str, stop_distance: float = STOP_DISTANCE) -> StopPlan:
    """Build a StopPlan the way Story 02's compute_stop_plan would, for a given side."""
    stop_px = ENTRY - stop_distance if side.upper() == "LONG" else ENTRY + stop_distance
    return StopPlan(
        stop_px=stop_px,
        stop_distance=stop_distance,
        k_used=2.5,
        basis="atr",
        regime=regime,
        reduce_size_signal=(regime == "VOLATILE"),
    )


def _cfg(**overrides: Any) -> dict[str, Any]:
    """Target-planner config sub-dict with documented defaults (SPEC-009 S13)."""
    base = {
        "min_r": 1.5,
        "min_r_trending": 1.5,
        "min_r_range": 2.0,
        "min_net_r": 0.5,
        "k_trail": 3.0,
        "n_trail": 22,
        "partial_size_pct_trending": 0.0,
        "partial_size_pct_range": 0.5,
        "breakeven_at_r": 1.0,
        "breakeven_enabled": True,
        "time_stop_bars": 24,
        # Cost model — low costs so the gate passes unless a test raises them.
        "entry_slippage_bps": 1.0,
        "exit_slippage_bps": 1.0,
        "taker_fee_entry_bps": 1.0,
        "taker_fee_exit_bps": 1.0,
        "expected_hold_hours": 4,
    }
    base.update(overrides)
    return base


def _feats(**overrides: Any) -> dict[str, Any]:
    base = {"atr_1m": 2.0, "spread_bps": 2.0, "funding_rate": 0.0}
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# Guard / failure-safe returns
# ---------------------------------------------------------------------------


class TestFailureSafe:
    def test_volatile_regime_returns_none(self):
        plan = compute_target_plan(_stop_plan("LONG", "VOLATILE"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is None

    def test_missing_atr_returns_none(self):
        feats = {"spread_bps": 2.0, "funding_rate": 0.0}  # no atr_1m
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, _cfg())
        assert plan is None

    def test_none_atr_returns_none(self):
        plan = compute_target_plan(
            _stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(atr_1m=None), _cfg()
        )
        assert plan is None

    def test_none_stop_plan_returns_none(self):
        assert compute_target_plan(None, ENTRY, "LONG", _feats(), _cfg()) is None

    def test_zero_entry_returns_none(self):
        assert compute_target_plan(_stop_plan("LONG", "RANGE"), 0.0, "LONG", _feats(), _cfg()) is None

    def test_negative_entry_returns_none(self):
        assert compute_target_plan(_stop_plan("LONG", "RANGE"), -5.0, "LONG", _feats(), _cfg()) is None

    def test_zero_stop_distance_returns_none(self):
        sp = _stop_plan("LONG", "RANGE", stop_distance=0.0)
        assert compute_target_plan(sp, ENTRY, "LONG", _feats(), _cfg()) is None

    def test_empty_features_returns_none_no_raise(self):
        # Missing ATR -> None, and must not raise.
        assert compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", {}, _cfg()) is None

    def test_bad_inputs_never_raise(self):
        for entry in (0.0, -1.0):
            assert compute_target_plan(_stop_plan("LONG", "RANGE"), entry, "LONG", {}, {}) is None


# ---------------------------------------------------------------------------
# RANGE regime — fixed target, no trail, partial scale-out
# ---------------------------------------------------------------------------


class TestRangeRegime:
    def test_fixed_target_long(self):
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        assert plan.regime == "RANGE"
        assert plan.net_target_1_px > ENTRY
        assert plan.expected_net_r > 0.0
        assert plan.trailing_atr_multiplier is None  # no Chandelier in range
        assert plan.partial_size_pct == pytest.approx(0.5)  # RANGE takes a partial

    def test_fixed_target_short(self):
        plan = compute_target_plan(_stop_plan("SHORT", "RANGE"), ENTRY, "SHORT", _feats(), _cfg())
        assert plan is not None
        assert plan.net_target_1_px < ENTRY  # target below entry for SHORT
        assert plan.expected_net_r > 0.0
        assert plan.trailing_atr_multiplier is None

    def test_range_uses_min_r_range_floor(self):
        # RANGE floor is min_r_range=2.0 -> gross target at entry + 2.0 * 2.0 = 104.0
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        assert plan.gross_target_1_px == pytest.approx(ENTRY + 2.0 * STOP_DISTANCE)


# ---------------------------------------------------------------------------
# TRENDING regime — Chandelier trail + min-R floor
# ---------------------------------------------------------------------------


class TestTrendingRegime:
    def test_trending_target_has_chandelier(self):
        plan = compute_target_plan(_stop_plan("LONG", "TRENDING"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        assert plan.regime == "TRENDING"
        assert plan.trailing_atr_multiplier == pytest.approx(3.0)  # k_trail

    def test_trending_gross_target_at_min_r_floor(self):
        plan = compute_target_plan(_stop_plan("LONG", "TRENDING"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        # GROSS target sits at the min_r_trending=1.5 floor -> entry + 1.5 * 2.0 = 103.0.
        # The NET target is the gross floor minus costs and only has to clear min_net_r.
        assert plan.gross_target_1_px == pytest.approx(ENTRY + 1.5 * STOP_DISTANCE)
        assert plan.net_target_1_px > ENTRY
        assert plan.expected_net_r >= _cfg()["min_net_r"]

    def test_trending_default_no_partial(self):
        plan = compute_target_plan(_stop_plan("LONG", "TRENDING"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        assert plan.partial_size_pct == pytest.approx(0.0)  # let trend winners run


# ---------------------------------------------------------------------------
# Net-of-costs expectancy gate (REPLACES the 2:1 rule)
# ---------------------------------------------------------------------------


class TestNetOfCostsGate:
    def test_cost_deduction_reduces_net_target(self):
        # Net target must be LESS favorable than the gross target by the cost band.
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        assert plan.net_target_1_px < plan.gross_target_1_px
        assert plan.cost_deduction_r > 0.0

    def test_cost_deduction_reduces_net_target_short(self):
        # For SHORT the gross target is BELOW entry; net target sits ABOVE gross
        # (less favorable = closer to / above entry).
        plan = compute_target_plan(_stop_plan("SHORT", "RANGE"), ENTRY, "SHORT", _feats(), _cfg())
        assert plan is not None
        assert plan.net_target_1_px > plan.gross_target_1_px
        assert plan.cost_deduction_r > 0.0

    def test_high_cost_returns_none(self):
        # Enormous fees/slippage drive net_target_r below min_net_r -> reject.
        cfg = _cfg(
            taker_fee_entry_bps=5000.0,
            taker_fee_exit_bps=5000.0,
            entry_slippage_bps=5000.0,
            exit_slippage_bps=5000.0,
        )
        feats = _feats(spread_bps=5000.0)
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, cfg)
        assert plan is None

    def test_expected_net_r_and_cost_stored(self):
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        assert plan.expected_net_r > 0.0
        assert plan.cost_deduction_r > 0.0
        # net R = gross floor R - cost R
        assert plan.expected_net_r == pytest.approx(2.0 - plan.cost_deduction_r, abs=1e-6)

    def test_net_target_must_clear_min_net_r(self):
        # gross floor min_r_range=2.0; min_net_r=1.9 leaves a thin band that costs
        # would breach -> reject. With min_net_r=0.5 the same plan passes.
        feats = _feats(spread_bps=2.0)
        tight = compute_target_plan(
            _stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, _cfg(min_net_r=1.999)
        )
        loose = compute_target_plan(
            _stop_plan("LONG", "RANGE"), ENTRY, "LONG", feats, _cfg(min_net_r=0.5)
        )
        assert tight is None
        assert loose is not None


# ---------------------------------------------------------------------------
# Funding sign (LONG pays SHORT when funding_rate > 0)
# ---------------------------------------------------------------------------


class TestFundingSign:
    def test_funding_positive_rate_worsens_long_net_target(self):
        # Positive funding_rate => LONG pays => net target moves further away (worse).
        no_fund = compute_target_plan(
            _stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(funding_rate=0.0), _cfg()
        )
        with_fund = compute_target_plan(
            _stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(funding_rate=0.01), _cfg()
        )
        assert no_fund is not None and with_fund is not None
        assert with_fund.cost_deduction_r > no_fund.cost_deduction_r
        assert with_fund.expected_net_r < no_fund.expected_net_r

    def test_funding_positive_rate_costs_short_too(self):
        # Funding is a cost on either side of the per-R screen; a SHORT receiving
        # funding still pays fees+slippage, so cost_deduction_r stays positive and
        # a larger |funding| does not flip it negative.
        plan = compute_target_plan(
            _stop_plan("SHORT", "RANGE"), ENTRY, "SHORT", _feats(funding_rate=0.01), _cfg()
        )
        assert plan is not None
        assert plan.cost_deduction_r > 0.0


# ---------------------------------------------------------------------------
# Breakeven + time-stop config surfacing
# ---------------------------------------------------------------------------


class TestBreakevenAndTimeStop:
    def test_breakeven_enabled_default_true(self):
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        assert plan.breakeven_enabled is True
        assert plan.breakeven_at_r == pytest.approx(1.0)

    def test_breakeven_disabled_propagates(self):
        plan = compute_target_plan(
            _stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg(breakeven_enabled=False)
        )
        assert plan is not None
        assert plan.breakeven_enabled is False

    def test_breakeven_missing_config_defaults(self):
        # Empty-ish config (only enough to pass the gate) -> documented defaults.
        cfg = {"min_r": 1.5, "min_net_r": 0.5}
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), cfg)
        assert plan is not None
        assert plan.breakeven_enabled is True  # default ON per SPEC-009 S5.2
        assert plan.breakeven_at_r == pytest.approx(1.0)

    def test_time_stop_bars_propagate_to_every_regime(self):
        # One global bar count; the position's own clock scales it (exits/time_stop.py).
        for regime in ("RANGE", "TRENDING"):
            plan = compute_target_plan(_stop_plan("LONG", regime), ENTRY, "LONG", _feats(), _cfg())
            assert plan is not None
            assert plan.time_stop_bars == 24

    def test_time_stop_zero_disables(self):
        plan = compute_target_plan(
            _stop_plan("LONG", "TRENDING"), ENTRY, "LONG", _feats(), _cfg(time_stop_bars=0)
        )
        assert plan is not None
        assert plan.time_stop_bars == 0

    def test_legacy_seconds_key_degrades_failure_safe(self):
        # compute_target_plan never raises into the trading path (SPEC-009 S9):
        # a legacy wall-clock key means no plan, not a silently mapped horizon.
        # The LOUD refusal happens at config load (see exits/time_stop.py).
        plan = compute_target_plan(
            _stop_plan("LONG", "TRENDING"), ENTRY, "LONG", _feats(), _cfg(time_stop_sec=3600)
        )
        assert plan is None


# ---------------------------------------------------------------------------
# build_context_from_signal additive wiring
# ---------------------------------------------------------------------------


class TestBuildContextWithTargetPlan:
    def _plan(self) -> TargetPlan:
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg())
        assert plan is not None
        return plan

    def test_target_plan_populates_targets(self):
        sp = _stop_plan("LONG", "RANGE")
        plan = self._plan()
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000,
            features={"oracle_px": ENTRY}, stop_plan=sp, target_plan=plan,
        )
        assert ctx.exit_rules.targets
        assert ctx.exit_rules.targets[0] == pytest.approx(plan.net_target_1_px)

    def test_target_plan_populates_partials(self):
        sp = _stop_plan("LONG", "RANGE")
        plan = self._plan()
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000,
            features={"oracle_px": ENTRY}, stop_plan=sp, target_plan=plan,
        )
        # RANGE partial fraction (0.5) is carried as a single-element list.
        assert ctx.exit_rules.partials == [pytest.approx(0.5)]

    def test_invalidation_price_still_from_stop_plan(self):
        sp = _stop_plan("LONG", "RANGE")
        plan = self._plan()
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000,
            features={"oracle_px": ENTRY}, stop_plan=sp, target_plan=plan,
        )
        assert ctx.exit_rules.invalidation_price == sp.stop_px
        assert ctx.stop_loss == sp.stop_px

    def test_no_target_plan_is_backward_compatible(self):
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000, features={"oracle_px": ENTRY}
        )
        assert ctx.exit_rules.targets == []
        assert ctx.exit_rules.partials == []

    def test_stop_plan_only_unchanged_behavior(self):
        # target_plan=None but stop_plan provided -> stop wiring intact, no targets.
        sp = _stop_plan("LONG", "RANGE")
        ctx = build_context_from_signal(
            "BTC", "setup_x", "LONG", 0.7, 1700000000000,
            features={"oracle_px": ENTRY}, stop_plan=sp,
        )
        assert ctx.stop_loss == sp.stop_px
        assert ctx.exit_rules.targets == []


# ---------------------------------------------------------------------------
# Purity
# ---------------------------------------------------------------------------


class TestPurity:
    def test_returns_targetplan_type(self):
        plan = compute_target_plan(_stop_plan("LONG", "RANGE"), ENTRY, "LONG", _feats(), _cfg())
        assert isinstance(plan, TargetPlan)

    def test_no_contracts_import(self):
        import exits.target_planner as mod

        tree = ast.parse(Path(mod.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "contracts" not in alias.name
            elif isinstance(node, ast.ImportFrom):
                assert node.module is None or "contracts" not in node.module
