"""Unit tests for the shared VP-confluence gate (``strategy/vp_confluence.py``).

The gate answers one question for the APA plugins — does a pattern's structural
level sit at the volume node its DoopieCash confirmation requires? — with a pure,
fail-open predicate. Fail-open is the load-bearing property: the LVN "void" arm is
None on most profiles (Snag #65), so an ABSENT node must never veto.
"""

from __future__ import annotations

import pytest

from domain.types import Side
from strategy.vp_confluence import (
    ARM_HVN,
    ARM_LVN,
    confluence_band_bps,
    level_confluent,
    passes_vp_confluence,
    required_node_px,
)


class TestRequiredNodePx:
    @pytest.mark.parametrize(
        "side,arm,key",
        [
            (Side.LONG, ARM_HVN, "vp_hvn_below"),   # long wants support below POC
            (Side.SHORT, ARM_HVN, "vp_hvn_above"),  # short wants resistance above POC
            (Side.LONG, ARM_LVN, "vp_lvn_below"),   # long's void is below
            (Side.SHORT, ARM_LVN, "vp_lvn_above"),  # short's void is above
        ],
    )
    def test_selects_side_and_arm_correct_key(self, side, arm, key):
        assert required_node_px({key: 123.0}, side, arm) == 123.0

    def test_absent_node_is_none(self):
        assert required_node_px({}, Side.LONG, ARM_LVN) is None

    def test_long_ignores_resistance_side_node(self):
        # A LONG reads only the support-side (below) node — a present above-node
        # must not be mistaken for its confluence target.
        assert required_node_px({"vp_hvn_above": 200.0}, Side.LONG, ARM_HVN) is None


class TestConfluenceBandBps:
    def test_floor_governs_during_atr_warmup(self):
        assert confluence_band_bps({"atr_1m": None}, 100.0, floor_bps=20.0, k=0.25) == 20.0

    def test_bad_price_returns_floor(self):
        assert confluence_band_bps({"atr_1m": 5.0}, 0.0, floor_bps=20.0, k=0.25) == 20.0

    def test_atr_term_widens_band_above_floor(self):
        # atr_pct = 3.0 / 100 * 1e4 = 300 bps; k × 300 = 75 > floor 20 → 75.
        band = confluence_band_bps({"atr_1m": 3.0}, 100.0, floor_bps=20.0, k=0.25)
        assert band == pytest.approx(75.0)

    def test_floor_wins_when_atr_term_smaller(self):
        # atr_pct = 0.5 / 100 * 1e4 = 50 bps; k × 50 = 12.5 < floor 20 → 20.
        assert confluence_band_bps({"atr_1m": 0.5}, 100.0, floor_bps=20.0, k=0.25) == 20.0


class TestLevelConfluent:
    def test_none_node_fail_open(self):
        assert level_confluent(100.0, None, 20.0) is True

    def test_none_level_fail_open(self):
        assert level_confluent(None, 100.0, 20.0) is True

    def test_within_band_passes(self):
        # band = 100 × 20/1e4 = 0.2; |100.1 - 100.0| = 0.1 ≤ 0.2 → pass.
        assert level_confluent(100.1, 100.0, 20.0) is True

    def test_outside_band_vetoes(self):
        assert level_confluent(105.0, 100.0, 20.0) is False

    def test_exact_boundary_passes(self):
        # band = 0.2; |100.2 - 100.0| = 0.2 ≤ 0.2 (inclusive) → pass.
        assert level_confluent(100.2, 100.0, 20.0) is True


class TestPassesVpConfluence:
    _CONFLUENT = {"mark_px": 100.0, "atr_1m": 0.5, "vp_hvn_below": 100.0}

    def test_disabled_always_passes(self):
        # A wildly-off level still passes when the gate is disabled (byte-identical
        # to pre-VP behaviour).
        feats = {"mark_px": 100.0, "vp_hvn_below": 1.0}
        assert passes_vp_confluence(
            feats, Side.LONG, 100.0,
            arm=ARM_HVN, enabled=False, floor_bps=20.0, k=0.25,
        ) is True

    def test_enabled_confluent_passes(self):
        assert passes_vp_confluence(
            self._CONFLUENT, Side.LONG, 100.0,
            arm=ARM_HVN, enabled=True, floor_bps=20.0, k=0.25,
        ) is True

    def test_enabled_present_node_far_vetoes(self):
        assert passes_vp_confluence(
            self._CONFLUENT, Side.LONG, 90.0,
            arm=ARM_HVN, enabled=True, floor_bps=20.0, k=0.25,
        ) is False

    def test_enabled_absent_node_fail_open(self):
        # No vp_hvn_below → node unavailable → must NOT veto (Snag #65 sparsity).
        feats = {"mark_px": 100.0, "atr_1m": 0.5}
        assert passes_vp_confluence(
            feats, Side.LONG, 90.0,
            arm=ARM_HVN, enabled=True, floor_bps=20.0, k=0.25,
        ) is True

    def test_enabled_no_price_fail_open(self):
        feats = {"vp_hvn_below": 100.0}  # no mark_px / oracle_px to size the band
        assert passes_vp_confluence(
            feats, Side.LONG, 90.0,
            arm=ARM_HVN, enabled=True, floor_bps=20.0, k=0.25,
        ) is True

    def test_oracle_px_fallback_sizes_band(self):
        feats = {"oracle_px": 100.0, "atr_1m": 0.5, "vp_hvn_below": 100.0}
        assert passes_vp_confluence(
            feats, Side.LONG, 100.0,
            arm=ARM_HVN, enabled=True, floor_bps=20.0, k=0.25,
        ) is True

    def test_unparseable_price_fail_open(self):
        feats = {"mark_px": "not-a-number", "vp_hvn_below": 100.0}
        assert passes_vp_confluence(
            feats, Side.LONG, 90.0,
            arm=ARM_HVN, enabled=True, floor_bps=20.0, k=0.25,
        ) is True

    def test_short_uses_above_node(self):
        # SHORT confluence reads vp_hvn_above; a resistance shelf at the level passes.
        feats = {"mark_px": 100.0, "atr_1m": 0.5, "vp_hvn_above": 100.0}
        assert passes_vp_confluence(
            feats, Side.SHORT, 100.0,
            arm=ARM_HVN, enabled=True, floor_bps=20.0, k=0.25,
        ) is True
