"""Unit tests for the pure no-trade-zone module (DoopieCash down-payment).

`src/risk/hl_no_trade_zone.py` is pure — no Redis, no agent state, no I/O. It owns
one free function, no_trade_zone_reason, that vetoes entries pinned at a Bollinger
%B extreme (LONG in the upper band, SHORT in the lower band) and fails open on a
disabled gate or uncomputable band.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from domain.types import Side
from risk.hl_no_trade_zone import no_trade_zone_reason

# Band [100, 200] → midpoint 150, span 100. %B = (price - 100) / 100.
_BAND = {"bb_upper_1m": 200.0, "bb_lower_1m": 100.0}
_ON = {
    "no_trade_zone_enabled": True,
    "no_trade_zone_long_max_pct_b": 0.70,
    "no_trade_zone_short_min_pct_b": 0.30,
}


def _cfg(**overrides):
    return {**_ON, **overrides}


class TestLongVeto:
    @pytest.mark.parametrize("price", [170.0, 180.0, 200.0, 250.0])
    def test_long_vetoed_at_or_above_long_max(self, price):
        # %B 0.70/0.80/1.00/1.50 — all >= 0.70 → vetoed.
        assert (
            no_trade_zone_reason(Side.LONG, price, _BAND, _ON)
            == "no_trade_zone_long_extended"
        )

    @pytest.mark.parametrize("price", [100.0, 130.0, 150.0, 169.0])
    def test_long_allowed_below_long_max(self, price):
        # %B 0.00/0.30/0.50/0.69 — all < 0.70 → allowed.
        assert no_trade_zone_reason(Side.LONG, price, _BAND, _ON) is None

    def test_long_max_boundary_is_inclusive(self):
        # %B exactly 0.70 is vetoed (>=).
        assert (
            no_trade_zone_reason(Side.LONG, 170.0, _BAND, _ON)
            == "no_trade_zone_long_extended"
        )


class TestShortVeto:
    @pytest.mark.parametrize("price", [130.0, 120.0, 100.0, 50.0])
    def test_short_vetoed_at_or_below_short_min(self, price):
        # %B 0.30/0.20/0.00/-0.50 — all <= 0.30 → vetoed.
        assert (
            no_trade_zone_reason(Side.SHORT, price, _BAND, _ON)
            == "no_trade_zone_short_extended"
        )

    @pytest.mark.parametrize("price", [131.0, 150.0, 180.0, 200.0])
    def test_short_allowed_above_short_min(self, price):
        # %B 0.31/0.50/0.80/1.00 — all > 0.30 → allowed.
        assert no_trade_zone_reason(Side.SHORT, price, _BAND, _ON) is None


class TestSideIsolation:
    def test_long_at_band_top_does_not_trigger_short_rule(self):
        # A LONG high in the band is vetoed by the long rule, not the short rule.
        assert (
            no_trade_zone_reason(Side.LONG, 190.0, _BAND, _ON)
            == "no_trade_zone_long_extended"
        )

    def test_short_low_in_band_does_not_trigger_long_rule(self):
        assert (
            no_trade_zone_reason(Side.SHORT, 110.0, _BAND, _ON)
            == "no_trade_zone_short_extended"
        )


class TestFailOpen:
    def test_disabled_gate_returns_none_even_at_extreme(self):
        cfg = _cfg(no_trade_zone_enabled=False)
        assert no_trade_zone_reason(Side.LONG, 250.0, _BAND, cfg) is None

    def test_missing_enabled_key_defaults_off(self):
        # Absent flag → opt-in default is off → no veto.
        assert no_trade_zone_reason(Side.LONG, 250.0, _BAND, {}) is None

    @pytest.mark.parametrize(
        "features",
        [
            {},  # no band at all
            {"bb_upper_1m": 200.0},  # lower missing
            {"bb_lower_1m": 100.0},  # upper missing
            {"bb_upper_1m": None, "bb_lower_1m": None},
        ],
    )
    def test_missing_band_fields_return_none(self, features):
        assert no_trade_zone_reason(Side.LONG, 250.0, features, _ON) is None

    @pytest.mark.parametrize(
        "features",
        [
            {"bb_upper_1m": 150.0, "bb_lower_1m": 150.0},  # zero span
            {"bb_upper_1m": 100.0, "bb_lower_1m": 200.0},  # inverted (negative span)
        ],
    )
    def test_degenerate_band_returns_none(self, features):
        assert no_trade_zone_reason(Side.LONG, 250.0, features, _ON) is None


class TestTunability:
    def test_tightening_long_max_to_midpoint_vetoes_upper_half(self):
        # long_max=0.50 → "longs only below the midpoint" (full DoopieCash rule).
        cfg = _cfg(no_trade_zone_long_max_pct_b=0.50)
        assert (
            no_trade_zone_reason(Side.LONG, 150.0, _BAND, cfg)
            == "no_trade_zone_long_extended"
        )
        assert no_trade_zone_reason(Side.LONG, 149.0, _BAND, cfg) is None

    def test_loosening_long_max_to_one_allows_band_top(self):
        # long_max=1.0 → only a price at/above the upper band is vetoed.
        cfg = _cfg(no_trade_zone_long_max_pct_b=1.0)
        assert no_trade_zone_reason(Side.LONG, 199.0, _BAND, cfg) is None
        assert (
            no_trade_zone_reason(Side.LONG, 200.0, _BAND, cfg)
            == "no_trade_zone_long_extended"
        )
