"""Unit tests for the structural range-based no-trade-zone module.

`src/risk/hl_no_trade_zone.py` owns one free function, no_trade_zone_reason, that:
  - Uses range_pct from the OnlineFeatureEngine structural range features (NOT %B).
  - Vetoes any entry (side-agnostic) when range_pct falls in the mid-range no-trade
    zone [no_trade_zone_mid_low, no_trade_zone_mid_high] (DoopieCash "Level 3").
  - Optionally vetoes a LONG whose range_pct >= no_trade_zone_long_max (top-of-range),
    and a SHORT whose range_pct <= no_trade_zone_short_min (bottom-of-range).
  - Fails open on a disabled gate, missing/degenerate features, or zero span.

All cases migrated from the %B proxy; %B input helpers replaced by range_pct inputs.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from domain.types import Side
from risk.hl_no_trade_zone import no_trade_zone_reason

# Structural range feature helpers.
# range_pct = (price - range_low) / (range_high - range_low)
# For a range [100, 200]: range_pct = (price - 100) / 100.
# Equivalent to the %B proxy for this band — values are numerically identical.
def _feat(range_pct: float | None) -> dict:
    """Build a features dict with the given range_pct."""
    return {"range_pct": range_pct}


_FEAT_FULL = _feat(0.55)  # mid-range, inside no-trade zone

# A config with all three gates active at standard thresholds.
_ON: dict = {
    "no_trade_zone_enabled": True,
    # Mid-range (side-agnostic) — DoopieCash "Level 3"
    "no_trade_zone_mid_low": 0.40,
    "no_trade_zone_mid_high": 0.60,
    # Directional extremes (kept for completeness)
    "no_trade_zone_long_max": 0.70,
    "no_trade_zone_short_min": 0.30,
}


def _cfg(**overrides) -> dict:
    return {**_ON, **overrides}


# ── AC2: mid-range no-trade zone, side-agnostic ──────────────────────────────

class TestMidRangeVeto:
    """When range_pct falls in [mid_low, mid_high], ALL entries are vetoed regardless
    of side (DoopieCash Level 3 / snag #50)."""

    @pytest.mark.parametrize("pct", [0.40, 0.50, 0.55, 0.60])
    def test_long_vetoed_in_mid_range(self, pct):
        reason = no_trade_zone_reason(Side.LONG, 0.0, _feat(pct), _ON)
        assert reason == "no_trade_zone_mid_range"

    @pytest.mark.parametrize("pct", [0.40, 0.50, 0.55, 0.60])
    def test_short_vetoed_in_mid_range(self, pct):
        reason = no_trade_zone_reason(Side.SHORT, 0.0, _feat(pct), _ON)
        assert reason == "no_trade_zone_mid_range"

    def test_mid_low_boundary_is_inclusive(self):
        # Exactly 0.40 → vetoed.
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.40), _ON)
            == "no_trade_zone_mid_range"
        )

    def test_mid_high_boundary_is_inclusive(self):
        # Exactly 0.60 → vetoed.
        assert (
            no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.60), _ON)
            == "no_trade_zone_mid_range"
        )

    def test_just_below_mid_low_allowed(self):
        # 0.399 → just outside the band → allowed by mid veto (may still hit directional).
        # With long_max=0.70 and short_min=0.30, 0.399 is a LONG in the lower zone → None.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.39), _ON) is None

    def test_just_above_mid_high_allowed(self):
        # 0.61 → above mid band; LONG at 0.61 < long_max 0.70 → None.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.61), _ON) is None


# ── AC1: range_pct is the source, NOT %B ─────────────────────────────────────

class TestRangePctSource:
    """The veto reads range_pct directly; bb_upper_1m / bb_lower_1m are irrelevant."""

    def test_range_pct_drives_mid_veto_not_bb(self):
        # Provide bb fields but no range_pct → fail-open (no range_pct → no veto).
        feats = {"bb_upper_1m": 200.0, "bb_lower_1m": 100.0}
        # Price would be %B=0.55 (in the mid-range zone) if %B were used — but since
        # range_pct is absent, the gate must fail open.
        assert no_trade_zone_reason(Side.LONG, 150.0, feats, _ON) is None

    def test_range_pct_in_features_drives_veto(self):
        # Provide only range_pct — no bb fields — and the veto fires.
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, {"range_pct": 0.50}, _ON)
            == "no_trade_zone_mid_range"
        )


# ── Directional extreme vetoes (migrated from %B proxy, same semantics) ──────

class TestLongVeto:
    """LONG at the top of the structural range (range_pct >= long_max) is vetoed."""

    @pytest.mark.parametrize("pct", [0.70, 0.80, 1.00, 1.50])
    def test_long_vetoed_at_or_above_long_max(self, pct):
        # range_pct >= 0.70 → but mid-range check fires first for [0.40, 0.60].
        # 0.70 is outside mid-range ([0.40,0.60]), so the directional rule applies.
        result = no_trade_zone_reason(Side.LONG, 0.0, _feat(pct), _ON)
        assert result == "no_trade_zone_long_extended"

    @pytest.mark.parametrize("pct", [0.00, 0.30, 0.39])
    def test_long_allowed_below_long_max_and_outside_mid(self, pct):
        # Below mid_low AND below long_max → allowed.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(pct), _ON) is None

    def test_long_max_boundary_is_inclusive(self):
        # Exactly 0.70 = long_max → vetoed as long_extended.
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.70), _ON)
            == "no_trade_zone_long_extended"
        )


class TestShortVeto:
    """SHORT at the bottom of the structural range (range_pct <= short_min) is vetoed."""

    @pytest.mark.parametrize("pct", [0.30, 0.20, 0.00, -0.50])
    def test_short_vetoed_at_or_below_short_min(self, pct):
        result = no_trade_zone_reason(Side.SHORT, 0.0, _feat(pct), _ON)
        assert result == "no_trade_zone_short_extended"

    @pytest.mark.parametrize("pct", [0.61, 0.80, 1.00])
    def test_short_allowed_above_short_min_and_outside_mid(self, pct):
        # Above mid_high AND above short_min → allowed.
        assert no_trade_zone_reason(Side.SHORT, 0.0, _feat(pct), _ON) is None

    def test_short_min_boundary_is_inclusive(self):
        assert (
            no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.30), _ON)
            == "no_trade_zone_short_extended"
        )


class TestSideIsolation:
    def test_long_at_top_triggers_long_rule_not_short(self):
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.90), _ON)
            == "no_trade_zone_long_extended"
        )

    def test_short_at_bottom_triggers_short_rule_not_long(self):
        assert (
            no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.10), _ON)
            == "no_trade_zone_short_extended"
        )

    def test_mid_range_veto_is_side_agnostic(self):
        long_reason = no_trade_zone_reason(Side.LONG, 0.0, _feat(0.50), _ON)
        short_reason = no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.50), _ON)
        assert long_reason == "no_trade_zone_mid_range"
        assert short_reason == "no_trade_zone_mid_range"


# ── AC3: fail-safe ────────────────────────────────────────────────────────────

class TestFailOpen:
    def test_disabled_gate_returns_none_even_in_mid_range(self):
        cfg = _cfg(no_trade_zone_enabled=False)
        # range_pct=0.55 would normally be vetoed.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.55), cfg) is None

    def test_missing_enabled_key_defaults_off(self):
        # Absent flag → opt-in default is off → no veto.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.55), {}) is None

    @pytest.mark.parametrize(
        "features",
        [
            {},                             # no range_pct at all
            {"range_pct": None},            # explicitly None (warmup)
            {"bb_upper_1m": 200.0, "bb_lower_1m": 100.0},  # only %B, no range_pct
        ],
    )
    def test_missing_range_pct_returns_none(self, features):
        assert no_trade_zone_reason(Side.LONG, 0.0, features, _ON) is None

    def test_zero_range_pct_does_not_raise(self):
        # range_pct=0.0 is a valid value (price at range_low).
        result = no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.0), _ON)
        # short_min=0.30, 0.0 <= 0.30 → vetoed as short_extended.
        assert result == "no_trade_zone_short_extended"

    def test_no_raise_on_exception_prone_inputs(self):
        """Must never raise even with unusual inputs."""
        # None price is ignored (price unused in range_pct mode).
        result = no_trade_zone_reason(Side.LONG, None, _feat(0.55), _ON)  # type: ignore[arg-type]
        assert result == "no_trade_zone_mid_range"


# ── AC4: no over-veto — clearly outside all zones returns None ────────────────

class TestNoOverVeto:
    """Entries with range_pct clearly outside all configured bands are allowed."""

    def test_long_just_below_mid_range_and_above_short_min_allowed(self):
        # range_pct=0.35 — below mid_low (0.40), above short_min (0.30) → None.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.35), _ON) is None

    def test_short_just_above_mid_range_and_below_long_max_allowed(self):
        # range_pct=0.65 — above mid_high (0.60), below long_max (0.70) → None.
        assert no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.65), _ON) is None

    def test_long_deep_low_not_mid_range_not_long_extended(self):
        # range_pct=0.05 — not in mid-range, not >= long_max, not <= short_min for LONG.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.05), _ON) is None

    def test_short_deep_high_not_mid_range_not_short_extended(self):
        # range_pct=0.95 — not in mid-range, not <= short_min, not >= long_max for SHORT.
        assert no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.95), _ON) is None


# ── AC5 proxy: new config knobs are used (config-driven behavior) ─────────────

class TestTunability:
    def test_narrowing_mid_range_band_allows_near_midpoint(self):
        # mid_low=0.49, mid_high=0.51: only the very midpoint is vetoed.
        cfg = _cfg(no_trade_zone_mid_low=0.49, no_trade_zone_mid_high=0.51)
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.50), cfg)
            == "no_trade_zone_mid_range"
        )
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.48), cfg) is None
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.52), cfg) is None

    def test_widening_mid_range_band_vetoes_more(self):
        # mid_low=0.30, mid_high=0.70: only the extremes escape.
        cfg = _cfg(no_trade_zone_mid_low=0.30, no_trade_zone_mid_high=0.70)
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.50), cfg)
            == "no_trade_zone_mid_range"
        )
        assert (
            no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.40), cfg)
            == "no_trade_zone_mid_range"
        )
        # 0.20 < mid_low (0.30) → not mid-range vetoed; SHORT @ 0.20 <= short_min 0.30 → vetoed.
        assert (
            no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.20), cfg)
            == "no_trade_zone_short_extended"
        )

    def test_tightening_long_max_to_midpoint_vetoes_upper_half(self):
        # long_max=0.50 + mid_high=0.50 (edge case): range_pct=0.50 hits mid-range first.
        cfg = _cfg(no_trade_zone_long_max=0.50)
        # range_pct=0.50 is in mid-range [0.40,0.60] → mid_range veto fires first.
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.50), cfg)
            == "no_trade_zone_mid_range"
        )
        # range_pct=0.61 is above mid-range and long_max=0.50 → long_extended.
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.61), cfg)
            == "no_trade_zone_long_extended"
        )

    def test_loosening_long_max_to_one_allows_band_top(self):
        # long_max=1.0 → only price at/above range_high is vetoed as long_extended.
        cfg = _cfg(no_trade_zone_long_max=1.0)
        # 0.99 < 1.0 and outside mid-range [0.40,0.60] → allowed.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.99), cfg) is None
        # Exactly 1.0 >= long_max (1.0) → vetoed.
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(1.0), cfg)
            == "no_trade_zone_long_extended"
        )

    def test_mid_range_gate_disabled_by_setting_inverted_bounds(self):
        # Setting mid_low > mid_high effectively disables the mid-range gate.
        cfg = _cfg(no_trade_zone_mid_low=0.60, no_trade_zone_mid_high=0.40)
        # range_pct=0.50 would normally be vetoed but mid_low > mid_high → no mid veto.
        # It's also < long_max (0.70) and > short_min (0.30) for LONG → None.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.50), cfg) is None


# ── B8b: interval-aware — the veto only applies to 1m-interval signals ─────────

class TestIntervalAware:
    """`range_pct` is a 1m-scale structural feature (most recent 1m close). Applying
    the veto to a 1d signal vetoes a daily-extreme fade for sitting mid-range on the
    *minutes* scale — a category error (report §3 B8b). The veto is exempt for any
    setup whose bar interval is not 1m; 1m stays byte-identical.
    """

    @pytest.mark.parametrize("pct", [0.40, 0.50, 0.55, 0.60])
    def test_daily_signal_not_vetoed_in_mid_range(self, pct):
        # Would be no_trade_zone_mid_range at 1m; at 1d the gate is exempt.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(pct), _ON, "1d") is None

    def test_daily_long_not_vetoed_at_top_of_range(self):
        # range_pct=0.90 → long_extended at 1m; None at 1d.
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.90), _ON, "1d") is None

    def test_daily_short_not_vetoed_at_bottom_of_range(self):
        # range_pct=0.10 → short_extended at 1m; None at 1d.
        assert no_trade_zone_reason(Side.SHORT, 0.0, _feat(0.10), _ON, "1d") is None

    @pytest.mark.parametrize("interval", ["5m", "15m", "1h", "4h", "1d"])
    def test_all_non_1m_intervals_exempt(self, interval):
        assert no_trade_zone_reason(Side.LONG, 0.0, _feat(0.50), _ON, interval) is None

    def test_explicit_1m_still_vetoes(self):
        # Passing "1m" explicitly is identical to the default.
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.50), _ON, "1m")
            == "no_trade_zone_mid_range"
        )

    def test_default_interval_is_1m(self):
        # Omitting the arg keeps the pre-B8b behaviour (veto fires at 1m).
        assert (
            no_trade_zone_reason(Side.LONG, 0.0, _feat(0.50), _ON)
            == "no_trade_zone_mid_range"
        )
