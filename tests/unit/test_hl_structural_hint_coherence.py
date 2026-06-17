"""Phase 1 (HL structural-R) — apply_targets_hint stays coherent once the
planner's own net_target_1_px is structural.

With the engine target now anchored to a (possibly closer) structural level, the
"first hint >= net_target_1_px" check must still:
  - ACCEPT a strategy hint at/beyond the structural floor (a reachable hint), and
  - REJECT a hint nearer than the structural floor (it would loosen the gate).

This guards against B inverting the comparison so a reachable structural hint is
wrongly rejected.
"""

from __future__ import annotations

import pytest

from exits.target_planner import TargetPlan
from exits.trade_intent_hints import apply_targets_hint

ENTRY = 100.0


def _structural_plan(side: str, net_px: float) -> TargetPlan:
    """A plan whose net_target_1_px is a STRUCTURAL level (target_basis='structure')."""
    return TargetPlan(
        regime="TRENDING",
        gross_target_1_px=ENTRY + 3.0 if side == "LONG" else ENTRY - 3.0,
        net_target_1_px=net_px,
        trailing_atr_multiplier=3.0,
        partial_size_pct=0.0,
        breakeven_at_r=1.0,
        breakeven_enabled=True,
        time_stop_sec=3600,
        expected_net_r=1.2,
        cost_deduction_r=0.05,
        target_basis="structure",
    )


class TestHintCoherenceWithStructuralTarget:
    def test_long_hint_at_structural_floor_accepted(self):
        plan = _structural_plan("LONG", 105.0)
        out = apply_targets_hint(plan, [105.0], ENTRY, "LONG")
        assert out.net_target_1_px == pytest.approx(105.0)

    def test_long_hint_beyond_structural_floor_accepted(self):
        plan = _structural_plan("LONG", 105.0)
        out = apply_targets_hint(plan, [107.0], ENTRY, "LONG")
        assert out.net_target_1_px == pytest.approx(107.0)

    def test_long_hint_inside_structural_floor_rejected(self):
        # A hint nearer than the structural net target would loosen the gate.
        plan = _structural_plan("LONG", 105.0)
        out = apply_targets_hint(plan, [103.0], ENTRY, "LONG")
        assert out is plan
        assert out.net_target_1_px == pytest.approx(105.0)

    def test_short_hint_at_structural_floor_accepted(self):
        plan = _structural_plan("SHORT", 95.0)
        out = apply_targets_hint(plan, [95.0], ENTRY, "SHORT")
        assert out.net_target_1_px == pytest.approx(95.0)

    def test_short_hint_inside_structural_floor_rejected(self):
        # For a SHORT, "nearer" = higher price (closer to entry).
        plan = _structural_plan("SHORT", 95.0)
        out = apply_targets_hint(plan, [97.0], ENTRY, "SHORT")
        assert out is plan
        assert out.net_target_1_px == pytest.approx(95.0)

    def test_structural_plan_target_basis_survives_hint_replacement(self):
        # Replacing the price keeps the plan's other fields (target_basis) intact.
        plan = _structural_plan("LONG", 105.0)
        out = apply_targets_hint(plan, [108.0], ENTRY, "LONG")
        assert out.target_basis == "structure"
