"""M1 seam — validated strategy trade-intent hints override the planner outputs.

apply_stop_hint / apply_targets_hint let a strategy's published stop_px/targets
replace the ATR/regime planner prices, but ONLY when the hint passes the same
safety floors the planners enforce. A hint can never create a plan from None
(VOLATILE no-TP, expectancy screen, and ATR-warmup decisions stand) and never
loosens safety (a stop tighter than the min_atr_pct floor would size LARGER
via stop-derived sizing, so it is rejected).
"""

from __future__ import annotations

import pytest

from exits.stop_engine import StopPlan
from exits.target_planner import TargetPlan
from exits.trade_intent_hints import (
    BASIS_STRATEGY_HINT,
    apply_stop_hint,
    apply_targets_hint,
)

ENTRY = 50_000.0
STOP_CFG = {"min_atr_pct": 0.0010}  # floor = 50.0 at ENTRY


def _stop_plan(**overrides: object) -> StopPlan:
    base = dict(
        stop_px=49_850.0,
        stop_distance=150.0,
        k_used=1.5,
        basis="atr",
        regime="RANGE",
        reduce_size_signal=False,
    )
    base.update(overrides)
    return StopPlan(**base)


def _target_plan(**overrides: object) -> TargetPlan:
    base = dict(
        regime="RANGE",
        gross_target_1_px=50_375.0,
        net_target_1_px=50_300.0,
        trailing_atr_multiplier=None,
        partial_size_pct=0.5,
        breakeven_at_r=1.0,
        breakeven_enabled=True,
        time_stop_sec=1800,
        expected_net_r=2.0,
        cost_deduction_r=0.05,
        targets_px=(),
        tranche_fractions=(),
    )
    base.update(overrides)
    return TargetPlan(**base)


class TestApplyStopHint:
    def test_long_hint_accepted_replaces_stop(self):
        out = apply_stop_hint(_stop_plan(), 49_700.0, ENTRY, "LONG", STOP_CFG)
        assert out.stop_px == 49_700.0
        assert out.stop_distance == pytest.approx(300.0)
        assert out.basis == BASIS_STRATEGY_HINT
        assert out.k_used == 0.0

    def test_short_hint_accepted(self):
        plan = _stop_plan(stop_px=50_150.0)
        out = apply_stop_hint(plan, 50_300.0, ENTRY, "SHORT", STOP_CFG)
        assert out.stop_px == 50_300.0
        assert out.stop_distance == pytest.approx(300.0)
        assert out.basis == BASIS_STRATEGY_HINT

    def test_regime_facts_preserved_on_accept(self):
        """reduce_size_signal/regime are regime properties, not stop properties —
        a VOLATILE half-size decision must survive the hint override."""
        plan = _stop_plan(regime="VOLATILE", reduce_size_signal=True, k_used=3.0)
        out = apply_stop_hint(plan, 49_600.0, ENTRY, "LONG", STOP_CFG)
        assert out.regime == "VOLATILE"
        assert out.reduce_size_signal is True

    def test_no_hint_returns_plan_unchanged(self):
        plan = _stop_plan()
        assert apply_stop_hint(plan, None, ENTRY, "LONG", STOP_CFG) is plan

    def test_no_plan_stays_none_even_with_hint(self):
        """ATR warmup -> planner None -> no trade via this path. A hint must not
        resurrect it (the floor cannot be validated without ATR context)."""
        assert apply_stop_hint(None, 49_700.0, ENTRY, "LONG", STOP_CFG) is None

    @pytest.mark.parametrize(
        ("side", "hint"),
        [
            ("LONG", 50_300.0),   # stop above entry on a long
            ("SHORT", 49_700.0),  # stop below entry on a short
            ("LONG", ENTRY),      # stop at entry = zero distance
        ],
    )
    def test_wrong_side_hint_falls_back(self, side: str, hint: float):
        plan = _stop_plan()
        out = apply_stop_hint(plan, hint, ENTRY, side, STOP_CFG)
        assert out is plan

    def test_hint_below_floor_falls_back(self):
        plan = _stop_plan()
        out = apply_stop_hint(plan, 49_990.0, ENTRY, "LONG", STOP_CFG)  # 10 < 50 floor
        assert out is plan

    def test_hint_exactly_at_floor_accepted(self):
        out = apply_stop_hint(_stop_plan(), 49_950.0, ENTRY, "LONG", STOP_CFG)
        assert out.stop_px == 49_950.0
        assert out.stop_distance == pytest.approx(50.0)

    def test_floor_default_applies_when_config_missing_key(self):
        out = apply_stop_hint(_stop_plan(), 49_990.0, ENTRY, "LONG", {})
        assert out.basis == "atr"  # rejected by the 0.0010 default floor

    def test_nan_hint_falls_back(self):
        plan = _stop_plan()
        assert apply_stop_hint(plan, float("nan"), ENTRY, "LONG", STOP_CFG) is plan


class TestApplyTargetsHint:
    def test_single_target_plan_takes_first_hint(self):
        plan = _target_plan()
        out = apply_targets_hint(plan, [50_400.0], ENTRY, "LONG")
        assert out.net_target_1_px == 50_400.0
        assert out.targets_px == ()  # still a legacy single-target plan

    def test_single_target_plan_ignores_extra_hints(self):
        out = apply_targets_hint(_target_plan(), [50_400.0, 50_800.0], ENTRY, "LONG")
        assert out.net_target_1_px == 50_400.0

    def test_ladder_plan_replaces_rungs_keeps_fractions(self):
        plan = _target_plan(
            targets_px=(50_300.0, 50_600.0), tranche_fractions=(0.4, 0.4)
        )
        out = apply_targets_hint(plan, [50_350.0, 50_900.0], ENTRY, "LONG")
        assert out.targets_px == (50_350.0, 50_900.0)
        assert out.net_target_1_px == 50_350.0
        assert out.tranche_fractions == (0.4, 0.4)

    def test_ladder_length_mismatch_falls_back(self):
        plan = _target_plan(
            targets_px=(50_300.0, 50_600.0), tranche_fractions=(0.4, 0.4)
        )
        out = apply_targets_hint(plan, [50_350.0, 50_700.0, 50_900.0], ENTRY, "LONG")
        assert out is plan

    def test_no_plan_stays_none_even_with_hints(self):
        """Planner None = VOLATILE no-TP / failed expectancy / warmup. A hint must
        not turn a deliberate stop-only trade into a TP trade."""
        assert apply_targets_hint(None, [50_400.0], ENTRY, "LONG") is None

    def test_empty_hints_return_plan_unchanged(self):
        plan = _target_plan()
        assert apply_targets_hint(plan, [], ENTRY, "LONG") is plan

    def test_wrong_side_hint_falls_back(self):
        plan = _target_plan()
        assert apply_targets_hint(plan, [49_600.0], ENTRY, "LONG") is plan

    def test_non_monotonic_hints_fall_back(self):
        plan = _target_plan(
            targets_px=(50_300.0, 50_600.0), tranche_fractions=(0.4, 0.4)
        )
        out = apply_targets_hint(plan, [50_900.0, 50_350.0], ENTRY, "LONG")
        assert out is plan

    def test_first_hint_tighter_than_net_floor_falls_back(self):
        """net_target_1_px already IS the minimum the expectancy screen accepts;
        a nearer first target would loosen the net-of-costs gate."""
        plan = _target_plan(net_target_1_px=50_300.0)
        out = apply_targets_hint(plan, [50_200.0], ENTRY, "LONG")
        assert out is plan

    def test_first_hint_equal_to_net_floor_accepted(self):
        out = apply_targets_hint(_target_plan(net_target_1_px=50_300.0), [50_300.0], ENTRY, "LONG")
        assert out.net_target_1_px == 50_300.0
        assert out is not None

    def test_short_side_descending_hints_accepted(self):
        plan = _target_plan(
            net_target_1_px=49_700.0,
            targets_px=(49_700.0, 49_400.0),
            tranche_fractions=(0.4, 0.4),
        )
        out = apply_targets_hint(plan, [49_650.0, 49_300.0], ENTRY, "SHORT")
        assert out.targets_px == (49_650.0, 49_300.0)

    def test_short_side_ascending_hints_fall_back(self):
        plan = _target_plan(net_target_1_px=49_700.0)
        assert apply_targets_hint(plan, [49_650.0, 49_800.0], ENTRY, "SHORT") is plan

    def test_nan_hint_falls_back(self):
        plan = _target_plan()
        assert apply_targets_hint(plan, [float("nan")], ENTRY, "LONG") is plan

    def test_nan_inside_ladder_falls_back(self):
        """NaN compares False against everything, so pairwise monotonicity alone
        would let a mid-ladder NaN through — the finiteness guard must catch it."""
        plan = _target_plan(
            targets_px=(50_300.0, 50_600.0), tranche_fractions=(0.4, 0.4)
        )
        out = apply_targets_hint(plan, [50_400.0, float("nan")], ENTRY, "LONG")
        assert out is plan

    def test_infinite_hints_fall_back(self):
        plan = _target_plan()
        assert apply_targets_hint(plan, [float("inf")], ENTRY, "LONG") is plan
        stop = _stop_plan()
        assert apply_stop_hint(stop, float("-inf"), ENTRY, "LONG", STOP_CFG) is stop
