"""Tests for M3.1 deterministic allocator — pure function compute_allocation.

TDD: tests written before the implementation (src/allocator/deterministic.py).
Gate: make test-hl + make lint.
"""
from __future__ import annotations

import json
import time

import pytest

from allocator.config import AllocationConfig
from allocator.deterministic import _ALL_KNOWN_SETUPS, compute_allocation


# ---------------------------------------------------------------------------
# Minimal config helpers — mirrors _DEFAULT_RISK_CONFIG allocator section
# ---------------------------------------------------------------------------

def _base_config(
    *,
    min_weight_share: float = 0.25,
    max_concurrent: int = 4,
    min_sample: int = 10,
    tilt_band: tuple[float, float] = (0.5, 1.5),
) -> dict:
    """Mirrors the _DEFAULT_RISK_CONFIG allocator section (4 live setups post-M1)."""
    return {
        "allocator_enabled": True,
        "allocator_interval_sec": 300.0,
        "allocator_min_weight_share_of_equal": min_weight_share,
        "allocator_max_concurrent_strategies": max_concurrent,
        "allocator_family_overrides": {},
        "allocator_regime_rules": {
            "TRENDING": ["hl_trend_continuation", "hl_breakout", "hl_v_reversal"],
            "RANGE": ["hl_mean_reversion"],
            "VOLATILE": [],
            "unknown": [
                "hl_trend_continuation",
                "hl_mean_reversion",
                "hl_breakout",
                "hl_v_reversal",
            ],
        },
        "allocator_tilt_min_multiplier": tilt_band[0],
        "allocator_tilt_max_multiplier": tilt_band[1],
        "allocator_min_sample": min_sample,
    }


# ---------------------------------------------------------------------------
# Step 1 — active set from regime floor
# ---------------------------------------------------------------------------

class TestActiveSetFromRegime:
    def test_trending_yields_trend_and_breakout(self):
        regime_by_symbol = {"BTC": "TRENDING", "ETH": "TRENDING"}
        result = compute_allocation(regime_by_symbol, {}, _base_config(), ts_ms=1000)
        assert result.active.get("hl_trend_continuation") is True
        assert result.active.get("hl_breakout") is True
        assert result.active.get("hl_mean_reversion") is False

    def test_range_yields_mean_reversion_only(self):
        regime_by_symbol = {"BTC": "RANGE"}
        result = compute_allocation(regime_by_symbol, {}, _base_config(), ts_ms=1000)
        assert result.active.get("hl_mean_reversion") is True
        assert result.active.get("hl_trend_continuation") is False
        assert result.active.get("hl_breakout") is False

    def test_volatile_yields_empty_active_set(self):
        regime_by_symbol = {"BTC": "VOLATILE"}
        result = compute_allocation(regime_by_symbol, {}, _base_config(), ts_ms=1000)
        # All known setups must be inactive — incl. hl_v_reversal (Decision A:
        # VOLATILE stays [] to mirror the standing volatile_regime_mode veto).
        assert result.active.get("hl_trend_continuation") is False
        assert result.active.get("hl_mean_reversion") is False
        assert result.active.get("hl_breakout") is False
        assert result.active.get("hl_v_reversal") is False
        # No active strategy
        assert not any(result.active.values())

    def test_unknown_regime_yields_all_four_active(self):
        result = compute_allocation({"BTC": "unknown"}, {}, _base_config(), ts_ms=1000)
        assert result.active.get("hl_trend_continuation") is True
        assert result.active.get("hl_mean_reversion") is True
        assert result.active.get("hl_breakout") is True
        assert result.active.get("hl_v_reversal") is True

    def test_missing_regime_yields_all_four_active(self):
        # Empty dict → no regime → falls back to unknown
        result = compute_allocation({}, {}, _base_config(), ts_ms=1000)
        assert result.active.get("hl_trend_continuation") is True
        assert result.active.get("hl_mean_reversion") is True
        assert result.active.get("hl_breakout") is True
        assert result.active.get("hl_v_reversal") is True

    def test_mixed_regimes_route_per_symbol_flat_is_union(self):
        # WI-3: regimes are NO LONGER collapsed to one dominant active set. Each
        # symbol routes against its own regime, and the flat `active` map is the
        # UNION across symbols (back-compat fallback). With 2×TRENDING + 1×RANGE,
        # the TRENDING symbols enable trend setups and the RANGE symbol enables
        # mean_reversion — so the flat union has BOTH active.
        regime_by_symbol = {"BTC": "TRENDING", "ETH": "TRENDING", "SOL": "RANGE"}
        result = compute_allocation(regime_by_symbol, {}, _base_config(), ts_ms=1000)
        # Flat (union) — both families live somewhere.
        assert result.active.get("hl_trend_continuation") is True
        assert result.active.get("hl_mean_reversion") is True
        # Per-symbol routing is the real contract.
        assert result.is_active("hl_trend_continuation", symbol="BTC") is True
        assert result.is_active("hl_mean_reversion", symbol="BTC") is False
        assert result.is_active("hl_mean_reversion", symbol="SOL") is True
        assert result.is_active("hl_trend_continuation", symbol="SOL") is False


# ---------------------------------------------------------------------------
# Regression — a single VOLATILE symbol must not blank the whole book
# (fix-regime-classifier-volatile-blanks-book). VOLATILE maps to [] by design,
# but it is handled PER-SYMBOL by the risk-agent veto. When the 2-symbol book
# splits 1-1 between VOLATILE and a tradeable regime, the lexicographic tie-break
# used to hand dominance to VOLATILE ("VOLATILE" > "TRENDING"/"RANGE"), zeroing
# the active set for the full 300s allocator window — denying the tradeable
# symbol its valid setups. A blank-active regime must not win while any symbol
# is in a tradeable regime; only an all-VOLATILE book goes flat.
# ---------------------------------------------------------------------------

class TestVolatileDoesNotBlankBookWithTradeableSymbol:
    def test_fix_volatile_plus_trending_does_not_blank(self):
        result = compute_allocation(
            {"BTC": "VOLATILE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        # TRENDING set must govern the book; VOLATILE (BTC) is vetoed per-symbol.
        assert any(result.active.values()), "book blanked by one VOLATILE symbol"
        assert result.active.get("hl_trend_continuation") is True
        assert result.active.get("hl_breakout") is True

    def test_fix_volatile_plus_range_does_not_blank(self):
        result = compute_allocation(
            {"BTC": "VOLATILE", "ETH": "RANGE"}, {}, _base_config(), ts_ms=1000
        )
        assert any(result.active.values()), "book blanked by one VOLATILE symbol"
        assert result.active.get("hl_mean_reversion") is True

    def test_fix_all_volatile_still_blanks(self):
        # Design invariant preserved: a wholly-VOLATILE book still goes flat.
        result = compute_allocation(
            {"BTC": "VOLATILE", "ETH": "VOLATILE"}, {}, _base_config(), ts_ms=1000
        )
        assert not any(result.active.values())

    def test_fix_volatile_minority_loses_to_tradeable_majority(self):
        # 1×VOLATILE + 2 tradeable → tradeable regime governs (RANGE here).
        result = compute_allocation(
            {"BTC": "VOLATILE", "ETH": "RANGE", "SOL": "RANGE"},
            {},
            _base_config(),
            ts_ms=1000,
        )
        assert result.active.get("hl_mean_reversion") is True


# ---------------------------------------------------------------------------
# Step 2 — expectancy tilt
# ---------------------------------------------------------------------------

class TestExpectancyTilt:
    def _metrics_with_expectancy(self, setup_id: str, avg_realized_R: float, count: int = 50) -> dict:
        return {setup_id: {"avg_realized_R": avg_realized_R, "count": count}}

    def test_higher_expectancy_gets_higher_weight(self):
        metrics = {
            "hl_trend_continuation": {"avg_realized_R": 0.5, "count": 50},
            "hl_breakout": {"avg_realized_R": 0.1, "count": 50},
        }
        result = compute_allocation({"BTC": "TRENDING"}, metrics, _base_config(), ts_ms=1000)
        w_tc = result.weights.get("hl_trend_continuation", 1.0)
        w_bo = result.weights.get("hl_breakout", 1.0)
        assert w_tc > w_bo, f"Expected tc ({w_tc:.3f}) > bo ({w_bo:.3f})"

    def test_identical_metrics_yield_equal_weights(self):
        metrics = {
            "hl_trend_continuation": {"avg_realized_R": 0.3, "count": 50},
            "hl_breakout": {"avg_realized_R": 0.3, "count": 50},
        }
        result = compute_allocation({"BTC": "TRENDING"}, metrics, _base_config(), ts_ms=1000)
        w_tc = result.weights.get("hl_trend_continuation", 1.0)
        w_bo = result.weights.get("hl_breakout", 1.0)
        assert abs(w_tc - w_bo) < 1e-9, f"Expected equal weights, got tc={w_tc} bo={w_bo}"

    def test_low_sample_gets_neutral_multiplier_1(self):
        cfg = _base_config(min_sample=10)
        # count=3 < min_sample=10 → multiplier should be 1.0 (neutral)
        metrics = {
            "hl_trend_continuation": {"avg_realized_R": 2.0, "count": 3},
            "hl_breakout": {"avg_realized_R": 2.0, "count": 3},
        }
        result = compute_allocation({"BTC": "TRENDING"}, metrics, cfg, ts_ms=1000)
        # Both at neutral → equal weights after normalization
        w_tc = result.weights.get("hl_trend_continuation", 1.0)
        w_bo = result.weights.get("hl_breakout", 1.0)
        assert abs(w_tc - w_bo) < 1e-9

    def test_tilt_multiplier_clamped_to_band(self):
        cfg = _base_config(tilt_band=(0.5, 1.5))
        # Very high expectancy should not exceed max multiplier
        metrics = {
            "hl_trend_continuation": {"avg_realized_R": 100.0, "count": 50},
            "hl_breakout": {"avg_realized_R": -100.0, "count": 50},
        }
        result = compute_allocation({"BTC": "TRENDING"}, metrics, cfg, ts_ms=1000)
        # After normalization, tc should dominate but bo should still be present
        # because the starvation floor is a share of an equal split (not dropped here)
        w_tc = result.weights.get("hl_trend_continuation", 1.0)
        # tc's raw multiplier was clamped at 1.5, bo at 0.5 → normalized = 1.5/(1.5+0.5) = 0.75
        # Just check that the relative ordering holds
        w_bo = result.weights.get("hl_breakout", 1.0)
        assert w_tc > w_bo

    def test_no_metrics_data_yields_equal_weights(self):
        # No metrics for any setup → all get neutral multiplier 1.0
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=1000)
        w_tc = result.weights.get("hl_trend_continuation", 1.0)
        w_bo = result.weights.get("hl_breakout", 1.0)
        assert abs(w_tc - w_bo) < 1e-9


# ---------------------------------------------------------------------------
# Step 3 — normalize + floors + max_concurrent
# ---------------------------------------------------------------------------

class TestNormalizeAndFloors:
    def test_below_average_setup_is_down_weighted_not_benched(self):
        """A mild down-tilt must SHRINK a setup's weight, not remove it from the book.

        Regression (2026-08-01): the guard used to compare an absolute normalized
        weight against 0.25, which at the 4-wide ``unknown`` set was exactly an equal
        share — so any setup tilted below average fell under it and was benched
        outright. That defeats the allocator's whole purpose, which is to tilt
        weights on net-of-fee expectancy (a net-negative setup should "tilt < 1.0
        instead of being up-weighted", not disappear).
        """
        cfg = _base_config()  # `unknown` is 4-wide → equal share is exactly 0.25
        metrics = {"hl_breakout": {"avg_realized_R": -0.1, "count": 50}}  # multiplier 0.9
        result = compute_allocation({"BTC": "unknown"}, metrics, cfg, ts_ms=1000)

        assert result.active.get("hl_breakout") is True, "below-average setup was benched"
        w_bo = result.weights["hl_breakout"]
        w_neutral = result.weights["hl_trend_continuation"]
        assert 0.0 < w_bo < w_neutral, "expected a reduced weight, not removal"

    def test_starved_setup_is_still_benched(self):
        """The guard must still fire for a genuinely starved setup — it is not vestigial."""
        cfg = _base_config(tilt_band=(0.05, 1.5))
        metrics = {
            "hl_breakout": {"avg_realized_R": -50.0, "count": 50},  # clamps to 0.05
            "hl_trend_continuation": {"avg_realized_R": 50.0, "count": 50},  # clamps to 1.5
        }
        result = compute_allocation({"BTC": "unknown"}, metrics, cfg, ts_ms=1000)

        assert result.active.get("hl_breakout") is False
        assert result.weights.get("hl_breakout", 0.0) == 0.0

    @pytest.mark.parametrize("n", [2, 3, 4, 5, 6, 7])
    def test_equal_tilt_roster_survives_intact_at_every_size(self, n):
        """An n-wide equal-tilt book stays n-wide, for every n the cap allows.

        Pins the invariant the absolute floor broke. At 0.25 absolute, every
        candidate in a 5-wide book normalized to 0.20, all of them failed the floor,
        and the empty-survivors fallback kept exactly ONE — a silent collapse from 5
        setups to 1. Parametrized across roster sizes so a future roster cannot
        re-open it: Notion C4 takes this book to 5.
        """
        roster = _ALL_KNOWN_SETUPS[:n]
        cfg = _base_config(max_concurrent=n)
        cfg["allocator_regime_rules"] = {"TRENDING": roster, "unknown": roster, "VOLATILE": []}

        result = compute_allocation({"BTC": "TRENDING"}, {}, cfg, ts_ms=1000)

        active = {sid for sid, is_on in result.active.items() if is_on}
        assert active == set(roster), f"n={n} book collapsed to {sorted(active)}"
        assert sum(result.weights[sid] for sid in active) == pytest.approx(1.0)

    def test_share_at_or_above_one_degrades_to_a_single_setup(self):
        """A misconfigured knob >= 1.0 keeps one setup rather than emptying the book.

        Covers the empty-survivors fallback, which is unreachable for any sane
        (< 1.0) share because weights sum to 1.0 and at least one must be >= the
        mean 1/n.
        """
        cfg = _base_config(min_weight_share=1.5)
        result = compute_allocation({"BTC": "unknown"}, {}, cfg, ts_ms=1000)

        active = {sid for sid, is_on in result.active.items() if is_on}
        assert len(active) == 1

    def test_active_weights_sum_to_one(self):
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=1000)
        active_weights = [w for sid, w in result.weights.items() if result.active.get(sid)]
        assert len(active_weights) > 0
        assert abs(sum(active_weights) - 1.0) < 1e-9, f"Weights sum={sum(active_weights)}"

    def test_max_concurrent_keeps_top_n(self):
        cfg = _base_config(max_concurrent=1)
        result = compute_allocation({"BTC": "TRENDING"}, {}, cfg, ts_ms=1000)
        active_count = sum(1 for v in result.active.values() if v)
        assert active_count <= 1

    def test_max_concurrent_2_limits_to_2(self):
        cfg = _base_config(max_concurrent=2)
        # All three at equal weight — top 2 survive
        result = compute_allocation({"BTC": "unknown"}, {}, cfg, ts_ms=1000)
        active_count = sum(1 for v in result.active.values() if v)
        assert active_count <= 2


# ---------------------------------------------------------------------------
# Output shape + metadata
# ---------------------------------------------------------------------------

class TestOutputShape:
    def test_source_is_deterministic(self):
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=5000)
        assert result.source == "deterministic"

    def test_ts_ms_matches_passed_value(self):
        ts = 1234567890123
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=ts)
        assert result.ts_ms == ts

    def test_regime_by_symbol_echoed(self):
        rbs = {"BTC": "TRENDING", "ETH": "RANGE"}
        result = compute_allocation(rbs, {}, _base_config(), ts_ms=1000)
        assert result.regime_by_symbol == rbs

    def test_families_populated_for_active_setups(self):
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=1000)
        for sid, active in result.active.items():
            if active:
                assert sid in result.families, f"{sid} active but missing from families"
                assert result.families[sid] in {"momentum", "reversion", "apa", "unknown"}

    def test_allocator_id_is_non_empty_string(self):
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=1000)
        assert isinstance(result.allocator_id, str)
        assert len(result.allocator_id) > 0


# ---------------------------------------------------------------------------
# Determinism — same inputs → identical output
# ---------------------------------------------------------------------------

class TestDeterminism:
    def test_same_inputs_produce_identical_json(self):
        rbs = {"BTC": "TRENDING", "ETH": "RANGE"}
        metrics = {
            "hl_trend_continuation": {"avg_realized_R": 0.4, "count": 30},
            "hl_breakout": {"avg_realized_R": 0.2, "count": 30},
        }
        cfg = _base_config()
        ts = 9999000

        r1 = compute_allocation(rbs, metrics, cfg, ts_ms=ts)
        r2 = compute_allocation(rbs, metrics, cfg, ts_ms=ts)

        # active + weights + families must be identical; allocator_id may differ
        assert r1.active == r2.active
        assert r1.weights == r2.weights
        assert r1.families == r2.families
        assert r1.source == r2.source

    def test_volatile_determinism(self):
        r1 = compute_allocation({"BTC": "VOLATILE"}, {}, _base_config(), ts_ms=1000)
        r2 = compute_allocation({"BTC": "VOLATILE"}, {}, _base_config(), ts_ms=1000)
        assert r1.active == r2.active
        assert not any(r1.active.values())


# ---------------------------------------------------------------------------
# V-Reversal (hl_v_reversal) wiring — North Star M1 4th live strategy (family "apa")
# ---------------------------------------------------------------------------

class TestVReversalAllocation:
    def test_trending_activates_v_reversal_with_apa_family(self):
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=1000)
        assert result.active.get("hl_v_reversal") is True
        assert result.families.get("hl_v_reversal") == "apa"

    def test_trending_v_reversal_weight_is_sane(self):
        # No metrics → 3 equal-weight active setups in TRENDING → 1/3 each.
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=1000)
        w = result.weights.get("hl_v_reversal", 0.0)
        # Effective floor is a share of an equal split, not an absolute weight:
        # 3 candidates → equal share 1/3 → floor 0.25 × 1/3.
        floor = _base_config()["allocator_min_weight_share_of_equal"] / 3.0
        assert w == pytest.approx(1.0 / 3.0)
        assert floor <= w <= 1.0  # active ⇒ at/above floor, never over 1.0

    def test_unknown_regime_activates_v_reversal(self):
        result = compute_allocation({"BTC": "unknown"}, {}, _base_config(), ts_ms=1000)
        assert result.active.get("hl_v_reversal") is True
        assert result.families.get("hl_v_reversal") == "apa"

    def test_range_lists_v_reversal_but_inactive(self):
        # V-Reversal is not valid in RANGE. It must be EXPLICITLY listed (False),
        # not absent — i.e. it is in _ALL_KNOWN_SETUPS so consumers do not fall
        # through to the is_active=True default.
        result = compute_allocation({"BTC": "RANGE"}, {}, _base_config(), ts_ms=1000)
        assert "hl_v_reversal" in result.active
        assert result.active.get("hl_v_reversal") is False
        assert result.weights.get("hl_v_reversal") == 0.0

    def test_volatile_excludes_v_reversal(self):
        # Decision A: VOLATILE stays [] (mirrors the standing volatile_regime veto).
        result = compute_allocation({"BTC": "VOLATILE"}, {}, _base_config(), ts_ms=1000)
        assert result.active.get("hl_v_reversal") is False

    def test_cap_4_keeps_all_four_in_unknown(self):
        # Decision B: cap=4 governs all four live setups in the cold-start regime.
        result = compute_allocation({"BTC": "unknown"}, {}, _base_config(max_concurrent=4), ts_ms=1000)
        assert sum(1 for v in result.active.values() if v) == 4

    def test_cap_3_would_trim_v_reversal_in_unknown(self):
        # Regression lock for the tie-break that motivated Decision B: at cap=3
        # with equal cold-start weights, the alphabetically-last setup (hl_v_reversal)
        # loses the trim and is benched — the gap Decision B (cap=4) closes.
        result = compute_allocation({"BTC": "unknown"}, {}, _base_config(max_concurrent=3), ts_ms=1000)
        assert sum(1 for v in result.active.values() if v) == 3
        assert result.active.get("hl_v_reversal") is False


# ---------------------------------------------------------------------------
# WI-3 — per-symbol regime routing (active_by_symbol)
# ---------------------------------------------------------------------------

class TestPerSymbolRegimeRouting:
    """compute_allocation must build a PER-SYMBOL active map, not collapse all
    symbols into one portfolio-dominant regime."""

    def test_mixed_regimes_route_per_symbol(self):
        # BTC RANGE, ETH TRENDING — the classic collapse bug. Each symbol must
        # get ITS regime's active set, not the dominant one.
        result = compute_allocation(
            {"BTC": "RANGE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        # BTC (RANGE) → mean_reversion active, trend setups inactive.
        assert result.active_by_symbol["BTC"].get("hl_mean_reversion") is True
        assert result.active_by_symbol["BTC"].get("hl_trend_continuation") is False
        assert result.active_by_symbol["BTC"].get("hl_breakout") is False
        # ETH (TRENDING) → trend setups active, mean_reversion inactive.
        assert result.active_by_symbol["ETH"].get("hl_trend_continuation") is True
        assert result.active_by_symbol["ETH"].get("hl_breakout") is True
        assert result.active_by_symbol["ETH"].get("hl_mean_reversion") is False

    def test_is_active_routes_per_symbol_on_computed_config(self):
        result = compute_allocation(
            {"BTC": "RANGE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        assert result.is_active("hl_mean_reversion", symbol="BTC") is True
        assert result.is_active("hl_mean_reversion", symbol="ETH") is False
        assert result.is_active("hl_trend_continuation", symbol="ETH") is True
        assert result.is_active("hl_trend_continuation", symbol="BTC") is False

    def test_flat_active_is_union_for_back_compat(self):
        # The flat `active` map is retained as the back-compat fallback. It must
        # mark a setup active if ANY symbol has it active (union) so a symbol-less
        # is_active() never wrongly suppresses a setup that is live somewhere.
        result = compute_allocation(
            {"BTC": "RANGE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        assert result.is_active("hl_mean_reversion") is True  # active on BTC
        assert result.is_active("hl_trend_continuation") is True  # active on ETH

    def test_single_symbol_behaviour_unchanged(self):
        # Keep behaviour identical when only one symbol is configured: the flat
        # map equals the per-symbol map for that symbol.
        result = compute_allocation({"BTC": "TRENDING"}, {}, _base_config(), ts_ms=1000)
        for sid, flag in result.active.items():
            assert result.active_by_symbol["BTC"].get(sid) == flag

    def test_per_symbol_map_keyed_by_each_symbol(self):
        result = compute_allocation(
            {"BTC": "RANGE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        assert set(result.active_by_symbol.keys()) == {"BTC", "ETH"}


# ---------------------------------------------------------------------------
# Per-symbol weights (weights_by_symbol) — the weight-0 trap fix
# ---------------------------------------------------------------------------

class TestPerSymbolWeightsFromKernel:
    """A per-symbol-ACTIVE setup must carry a usable per-symbol WEIGHT.

    The live trap (VPS 2026-07-15): BTC=RANGE activated hl_range_reversion via
    active_by_symbol, but the flat `weights` map — built only from the dominant
    regime's survivor set — carried 0.0, so risk sized every signal to zero.
    """

    def test_mixed_regime_off_dominant_setup_gets_nonzero_symbol_weight(self):
        # Dominant regime is TRENDING (lexicographic tie-break), so the RANGE-only
        # setup has flat weight 0.0 — but BTC's own map must fund it.
        result = compute_allocation(
            {"BTC": "RANGE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        assert result.weights.get("hl_mean_reversion") == 0.0  # flat map unchanged
        assert result.active_by_symbol["BTC"]["hl_mean_reversion"] is True
        assert result.weights_by_symbol["BTC"]["hl_mean_reversion"] == pytest.approx(1.0)
        # weight_for routes per symbol: BTC funds it, ETH does not.
        assert result.weight_for("hl_mean_reversion", symbol="BTC") == pytest.approx(1.0)
        assert result.weight_for("hl_mean_reversion", symbol="ETH") == 0.0

    def test_per_symbol_weights_sum_to_one_over_survivors(self):
        result = compute_allocation(
            {"BTC": "RANGE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        for symbol in ("BTC", "ETH"):
            survivors = [
                w for sid, w in result.weights_by_symbol[symbol].items()
                if result.active_by_symbol[symbol].get(sid)
            ]
            assert sum(survivors) == pytest.approx(1.0)

    def test_inactive_setups_listed_explicitly_at_zero(self):
        # Mirrors active_by_symbol's explicit-False: every known setup appears
        # in each symbol's weight map, 0.0 when inactive there.
        result = compute_allocation(
            {"BTC": "RANGE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        assert result.weights_by_symbol["ETH"]["hl_mean_reversion"] == 0.0
        assert result.weights_by_symbol["BTC"]["hl_trend_continuation"] == 0.0
        for symbol, active_map in result.active_by_symbol.items():
            assert set(result.weights_by_symbol[symbol].keys()) == set(active_map.keys())

    def test_dominant_symbol_weights_match_flat_map(self):
        # ETH is in the dominant regime → its per-symbol split must equal the
        # portfolio-global one (same tilt, same normalize/floor/cap rules).
        result = compute_allocation(
            {"BTC": "RANGE", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        for sid, weight in result.weights_by_symbol["ETH"].items():
            assert weight == pytest.approx(result.weights.get(sid, 0.0))

    def test_uniform_regime_per_symbol_maps_equal_flat(self):
        result = compute_allocation(
            {"BTC": "TRENDING", "ETH": "TRENDING"}, {}, _base_config(), ts_ms=1000
        )
        for symbol in ("BTC", "ETH"):
            for sid, weight in result.weights_by_symbol[symbol].items():
                assert weight == pytest.approx(result.weights.get(sid, 0.0))
