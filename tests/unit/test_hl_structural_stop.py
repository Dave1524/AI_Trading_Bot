"""Phase 1 (HL structural-R) — Structural Level-2 protective stop.

Reworks ``_apply_structure_override`` to read the PUBLISHED range levels
(``range_key_lower``/``range_low`` for LONG, ``range_key_upper``/``range_high``
for SHORT) instead of the never-written ``key_level``. DoopieCash Level-2: the
stop sits a buffer BEYOND the structural level and is preferred ONLY when that is
WIDER than the bare k*ATR stop (so the Level-1 stop-hunt wick cannot reach it).
The ``min_atr_pct`` floor still applies; structure must never make the stop
TIGHTER than ATR-min (a tighter stop sizes the position LARGER — the one
direction that loosens risk). Warmup / absent range levels -> pure ATR.

Pure synthetic dicts — no Redis, no I/O.
"""

from __future__ import annotations

from typing import Any

import pytest

from exits.stop_engine import compute_stop_plan

ENTRY = 100.0
ATR = 2.0


def _cfg(**overrides: Any) -> dict[str, Any]:
    base = {
        "k_atr_trend": 2.5,
        "k_atr_range": 1.5,
        "k_atr_volatile": 3.0,
        "structure_anchor": True,
        "structure_level": "key",
        "structure_buffer_pct": 0.001,
        "atr_key": "atr_1m",
        "min_atr_pct": 0.0010,
    }
    base.update(overrides)
    return base


def _regime(token: str) -> dict[str, Any]:
    return {"regime": token, "ts_ms": 1700000000000}


# ── LONG: structural key level wider than ATR -> Level-2 structure stop ──────


class TestLongStructuralStop:
    def test_long_key_level_wider_than_atr_uses_structure(self):
        # entry=100, atr=2, k=2.5 -> atr stop dist = 5.0 (atr stop at 95.0).
        # range_key_lower=90 is 10 below entry — WIDER than the 5-wide ATR band.
        # Level-2: stop a buffer BELOW 90 -> 90*(1-0.001)=89.91.
        feats = {"atr_1m": ATR, "range_key_lower": 90.0, "range_low": 80.0}
        plan = compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.basis == "structure"
        assert plan.stop_px == pytest.approx(90.0 * (1 - 0.001))  # 89.91
        assert plan.stop_px < 90.0  # beyond (below) the level
        # WIDER than the bare ATR stop distance (5.0)
        assert plan.stop_distance > 2.5 * ATR
        assert plan.stop_distance == pytest.approx(ENTRY - 90.0 * (1 - 0.001))

    def test_long_structure_distance_exceeds_atr_distance(self):
        feats = {"atr_1m": ATR, "range_key_lower": 90.0}
        plan = compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        atr_only = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
        assert atr_only is not None
        assert plan.stop_distance > atr_only.stop_distance

    def test_long_uses_range_low_when_level_extreme(self):
        # structure_level="extreme" -> use range_low (80) not range_key_lower (90).
        feats = {"atr_1m": ATR, "range_key_lower": 90.0, "range_low": 80.0}
        plan = compute_stop_plan(
            ENTRY, "LONG", feats, _regime("TRENDING"), _cfg(structure_level="extreme")
        )
        assert plan is not None
        assert plan.basis == "structure"
        assert plan.stop_px == pytest.approx(80.0 * (1 - 0.001))

    def test_long_stop_below_entry(self):
        feats = {"atr_1m": ATR, "range_key_lower": 90.0}
        plan = compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.stop_px < ENTRY


# ── SHORT mirror: structural key level wider than ATR ────────────────────────


class TestShortStructuralStop:
    def test_short_key_level_wider_than_atr_uses_structure(self):
        # SHORT entry=100, atr=2, k(range)=1.5 -> atr stop dist=3.0 (atr stop at 103).
        # range_key_upper=110 is 10 above entry — WIDER than the 3-wide ATR band.
        # Level-2: stop a buffer ABOVE 110 -> 110*(1+0.001)=110.11.
        feats = {"atr_1m": ATR, "range_key_upper": 110.0, "range_high": 120.0}
        plan = compute_stop_plan(ENTRY, "SHORT", feats, _regime("RANGE"), _cfg())
        assert plan is not None
        assert plan.basis == "structure"
        assert plan.stop_px == pytest.approx(110.0 * (1 + 0.001))  # 110.11
        assert plan.stop_px > 110.0  # beyond (above) the level
        assert plan.stop_distance > 1.5 * ATR

    def test_short_uses_range_high_when_level_extreme(self):
        feats = {"atr_1m": ATR, "range_key_upper": 110.0, "range_high": 120.0}
        plan = compute_stop_plan(
            ENTRY, "SHORT", feats, _regime("RANGE"), _cfg(structure_level="extreme")
        )
        assert plan is not None
        assert plan.basis == "structure"
        assert plan.stop_px == pytest.approx(120.0 * (1 + 0.001))

    def test_short_stop_above_entry(self):
        feats = {"atr_1m": ATR, "range_key_upper": 110.0}
        plan = compute_stop_plan(ENTRY, "SHORT", feats, _regime("RANGE"), _cfg())
        assert plan is not None
        assert plan.stop_px > ENTRY


# ── Floor: structure TIGHTER than ATR must NOT tighten (guards sizing-up) ─────


class TestStructureNeverTightens:
    def test_long_structure_tighter_than_atr_keeps_atr(self):
        # range_key_lower=98 is only 2 below entry — INSIDE the 5-wide ATR band.
        # Level-2 says: prefer structure ONLY when wider. So keep the ATR stop.
        feats = {"atr_1m": ATR, "range_key_lower": 98.0}
        plan = compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.basis == "atr"
        assert plan.stop_px == pytest.approx(ENTRY - 2.5 * ATR)  # 95.0 — ATR retained
        assert plan.stop_distance == pytest.approx(2.5 * ATR)

    def test_short_structure_tighter_than_atr_keeps_atr(self):
        feats = {"atr_1m": ATR, "range_key_upper": 102.0}
        plan = compute_stop_plan(ENTRY, "SHORT", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.basis == "atr"
        assert plan.stop_px == pytest.approx(ENTRY + 2.5 * ATR)  # 105.0

    def test_structure_never_sizes_larger_than_atr(self):
        # The invariant: whichever basis wins, the stop distance is >= the ATR
        # distance (never tighter, which would size the position larger).
        for feats in (
            {"atr_1m": ATR, "range_key_lower": 98.0},   # tighter -> ATR wins
            {"atr_1m": ATR, "range_key_lower": 90.0},   # wider -> structure wins
        ):
            plan = compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg())
            atr_only = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
            assert plan is not None and atr_only is not None
            assert plan.stop_distance >= atr_only.stop_distance - 1e-9


# ── Warmup / absent / toggle-off -> pure ATR (failure-safe regression) ───────


class TestStructuralStopFallback:
    def test_absent_range_levels_is_pure_atr(self):
        plan = compute_stop_plan(ENTRY, "LONG", {"atr_1m": ATR}, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.basis == "atr"
        assert plan.stop_px == pytest.approx(ENTRY - 2.5 * ATR)

    def test_none_range_levels_is_pure_atr(self):
        # Warmup publishes the keys as None (< range_min_bars). Must be pure ATR.
        feats = {"atr_1m": ATR, "range_key_lower": None, "range_low": None}
        plan = compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.basis == "atr"

    def test_structure_anchor_off_is_pure_atr(self):
        feats = {"atr_1m": ATR, "range_key_lower": 90.0}
        plan = compute_stop_plan(
            ENTRY, "LONG", feats, _regime("TRENDING"), _cfg(structure_anchor=False)
        )
        assert plan is not None
        assert plan.basis == "atr"
        assert plan.stop_px == pytest.approx(ENTRY - 2.5 * ATR)

    def test_warmup_atr_none_returns_none_even_with_structure(self):
        feats = {"atr_1m": None, "range_key_lower": 90.0}
        assert compute_stop_plan(ENTRY, "LONG", feats, _regime("TRENDING"), _cfg()) is None

    def test_structure_below_min_floor_still_floored(self):
        # A too-fine ATR floors to min_atr_pct; an even-tighter structure inside it
        # must not tighten below the floor. entry 1640, atr 0.18 -> floor 1.64.
        # range_key_lower=1639.9 is 0.10 below entry — tighter than the floor.
        feats = {"atr_1m": 0.18, "range_key_lower": 1639.9}
        plan = compute_stop_plan(1640.0, "LONG", feats, _regime("TRENDING"), _cfg())
        assert plan is not None
        assert plan.stop_distance >= 1.64 - 1e-9
        assert plan.stop_px <= 1640.0 - 1.64 + 1e-9
