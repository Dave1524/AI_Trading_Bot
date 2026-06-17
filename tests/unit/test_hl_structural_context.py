"""Phase 1 (HL structural-R) — pre-trade context honesty.

build_context_from_signal populates the previously-stubbed ``key_level`` and
``fta_zone`` from the SAME published range levels the stop/target engines read,
so the persisted PreTradeContext is structurally truthful (and framework-gate
completeness rises). Purely additive: absent range levels keep the existing
behaviour (key_level falls back to oracle/mark; fta_zone stays the stub).
"""

from __future__ import annotations

import pytest

from pre_trade.context import DEFAULT_FTA_ZONE, build_context_from_signal


def _range_feats(side_px: float = 100.0) -> dict:
    # range_low=80, range_high=120 -> span=40, mid=100, key_upper=110, key_lower=90.
    return {
        "oracle_px": side_px,
        "mark_px": side_px,
        "range_low": 80.0,
        "range_high": 120.0,
        "range_mid": 100.0,
        "range_key_upper": 110.0,
        "range_key_lower": 90.0,
        "range_pct": (side_px - 80.0) / 40.0,
    }


class TestContextKeyLevelFromStructure:
    def test_long_key_level_is_lower_structural_level(self):
        ctx = build_context_from_signal(
            "BTC", "hl_trend", "LONG", 0.7, 1700000000000, features=_range_feats()
        )
        # LONG's relevant structural level is the support below — range_key_lower.
        assert ctx.key_level == pytest.approx(90.0)

    def test_short_key_level_is_upper_structural_level(self):
        ctx = build_context_from_signal(
            "ETH", "hl_trend", "SHORT", 0.7, 1700000000000, features=_range_feats()
        )
        assert ctx.key_level == pytest.approx(110.0)

    def test_absent_range_levels_key_level_falls_back_to_oracle(self):
        ctx = build_context_from_signal(
            "BTC", "hl_trend", "LONG", 0.7, 1700000000000,
            features={"oracle_px": 97000.0, "mark_px": 97010.0},
        )
        assert ctx.key_level == pytest.approx(97000.0)

    def test_none_range_levels_key_level_falls_back(self):
        ctx = build_context_from_signal(
            "BTC", "hl_trend", "LONG", 0.7, 1700000000000,
            features={"oracle_px": 50000.0, "range_key_lower": None},
        )
        assert ctx.key_level == pytest.approx(50000.0)


class TestContextFtaZoneFromStructure:
    def test_fta_zone_is_no_trade_band_in_price(self):
        ctx = build_context_from_signal(
            "BTC", "hl_trend", "LONG", 0.7, 1700000000000, features=_range_feats()
        )
        # No-trade band = [low + 0.40*span, low + 0.60*span] = [96.0, 104.0].
        assert ctx.fta_zone[0] == pytest.approx(96.0)
        assert ctx.fta_zone[1] == pytest.approx(104.0)

    def test_absent_range_levels_fta_zone_is_stub(self):
        ctx = build_context_from_signal(
            "BTC", "hl_trend", "LONG", 0.7, 1700000000000,
            features={"oracle_px": 97000.0},
        )
        assert ctx.fta_zone == DEFAULT_FTA_ZONE

    def test_degenerate_zero_span_fta_zone_is_stub(self):
        ctx = build_context_from_signal(
            "BTC", "hl_trend", "LONG", 0.7, 1700000000000,
            features={"oracle_px": 100.0, "range_low": 100.0, "range_high": 100.0},
        )
        assert ctx.fta_zone == DEFAULT_FTA_ZONE


class TestContextCompletenessRises:
    def test_structural_context_raises_completeness(self):
        from pre_trade.framework_gate import completeness_count

        baseline = build_context_from_signal(
            "BTC", "hl_trend", "LONG", 0.7, 1700000000000,
            features={"oracle_px": 100.0},
        )
        structural = build_context_from_signal(
            "BTC", "hl_trend", "LONG", 0.7, 1700000000000, features=_range_feats()
        )
        # fta_zone now filled (it was the stub in baseline) -> at least +1.
        assert completeness_count(structural) >= completeness_count(baseline) + 1
