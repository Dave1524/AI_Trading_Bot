"""Unit tests for Abrupte Ontsnapping — DoopieCash APA high-vol range-breakout
plugin (Snag #48).

Entry model (breakout-retest continuation):
  1. Break: a 1m bar's range_pct > 1.0 (up-break above range_high) or < 0.0
     (down-break below range_low) on HIGH volume (rel_volume_1m >= rel_volume_min).
  2. Retest: price pulls back within retest_band_bps of the broken level.
  3. Rejection confirm: l2_imbalance confirms direction (>0 for LONG, <0 for SHORT).
  4. Entry in the break direction; stop_px set just beyond the broken level.

Acceptance criteria (all must be covered by a failing→passing test):
  AC1. Returns None during warmup (range levels None, or < lookback_bars history).
  AC2. volatility_lockout() checked first; True → None.
  AC3. Returns Signal only when steps 2–4 all hold; otherwise None. Never raises.
  AC4. Low-volume break (rel_volume_1m < rel_volume_min) does not arm an entry.
  AC5. LONG only on up-break retest, SHORT only on down-break retest.
  AC6. Enriched Signal: setup_id, confidence, management_profile, stop_px, rationale,
       entry_conditions all set.
  AC7. Registered via @register; built by build_enabled when in strategies_enabled.
  AC8. Allocator does not veto once wired (active in regime; no allocator_inactive).
"""

from __future__ import annotations

import pytest

from domain.types import Side
from strategy.meta import StrategyMeta
from strategy.plugins.abrupte_ontsnapping import (
    SETUP_ID,
    AbrupteOntsnappingStrategy,
)
from strategy.registry import build_enabled, get, get_meta

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SETUP_ID_EXPECTED = "hl_abrupte_ontsnapping"

_BASE_CONFIG = {
    "rel_volume_min": 1.8,
    "lookback_bars": 5,
    "retest_band_bps": 15.0,
    "level_buffer_bps": 10.0,
    "imbalance_min": 0.05,
    "confidence": 0.65,
    "default_size": 1.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
    "management_profiles": {
        SETUP_ID_EXPECTED: {"stop_style": "ratchet", "tp_split": "40_40_20"},
    },
}


def _config(**overrides) -> dict:
    base = dict(_BASE_CONFIG)
    base.update(overrides)
    return base


def _strategy(**overrides) -> AbrupteOntsnappingStrategy:
    return AbrupteOntsnappingStrategy(_config(**overrides))


def _features(
    *,
    mark_px: float = 100.0,
    range_high: float | None = 101.0,
    range_low: float | None = 99.0,
    range_pct: float | None = 0.5,          # within range (not a break)
    rel_volume_1m: float | None = 1.0,      # below rel_volume_min default
    l2_imbalance: float | None = 0.2,
    spread_bps: float = 2.0,
    atr_1m: float | None = None,
    oracle_px: float | None = 100.0,
    symbol: str = "BTC",
    updated_ts_ms: int = 1_700_000_000_000,
) -> dict:
    """Minimal feature snapshot safe for no-lockout, no-break scenario."""
    return {
        "mark_px": mark_px,
        "oracle_px": oracle_px,
        "range_high": range_high,
        "range_low": range_low,
        "range_pct": range_pct,
        "rel_volume_1m": rel_volume_1m,
        "l2_imbalance": l2_imbalance,
        "spread_bps": spread_bps,
        "atr_1m": atr_1m,
        "symbol": symbol,
        "updated_ts_ms": updated_ts_ms,
    }


def _feed_break_then_retest(
    s: AbrupteOntsnappingStrategy,
    *,
    break_range_pct: float,
    break_rel_volume: float,
    retest_mark_px: float,
    range_high: float = 101.0,
    range_low: float = 99.0,
    retest_l2_imbalance: float = 0.2,
    retest_range_pct: float = 0.5,
    lookback_bars: int = 5,
) -> object:
    """Feed a high-volume break bar + (lookback_bars-1) no-signal bars + retest bar.

    Returns the Signal (or None) from the final retest call.
    """
    # Break bar: range_pct signals a break; rel_volume_1m is the test value
    break_feats = _features(
        mark_px=range_high + 0.5 if break_range_pct > 1.0 else range_low - 0.5,
        range_high=range_high,
        range_low=range_low,
        range_pct=break_range_pct,
        rel_volume_1m=break_rel_volume,
        l2_imbalance=0.0,  # no imbalance on break bar
    )
    s.on_bar(break_feats)

    # Padding bars within lookback: no-break bars to age the history
    for i in range(lookback_bars - 2):
        s.on_bar(_features(
            range_high=range_high,
            range_low=range_low,
            range_pct=0.5,
            rel_volume_1m=1.0,
            updated_ts_ms=1_700_000_000_000 + (i + 1) * 1_000,
        ))

    # Retest bar: price near broken level, l2_imbalance confirms
    retest_feats = _features(
        mark_px=retest_mark_px,
        range_high=range_high,
        range_low=range_low,
        range_pct=retest_range_pct,
        rel_volume_1m=1.0,    # normal volume on retest
        l2_imbalance=retest_l2_imbalance,
        updated_ts_ms=1_700_000_000_000 + lookback_bars * 1_000,
    )
    return s.on_bar(retest_feats)


# ---------------------------------------------------------------------------
# AC1: Warmup — None when range levels missing or history insufficient
# ---------------------------------------------------------------------------

class TestWarmup:
    def test_no_range_high_returns_none(self):
        """Missing range_high → warmup, None."""
        s = _strategy()
        result = s.on_bar(_features(range_high=None, range_low=99.0))
        assert result is None

    def test_no_range_low_returns_none(self):
        """Missing range_low → warmup, None."""
        s = _strategy()
        result = s.on_bar(_features(range_high=101.0, range_low=None))
        assert result is None

    def test_no_range_pct_returns_none(self):
        """Missing range_pct → warmup, None."""
        s = _strategy()
        result = s.on_bar(_features(range_pct=None))
        assert result is None

    def test_all_none_features_no_crash(self):
        """All-None features must not raise and must return None."""
        s = _strategy()
        result = s.on_bar({})
        assert result is None

    def test_no_break_in_lookback_returns_none(self):
        """5 bars with range_pct always within [0, 1] — no break recorded → None."""
        s = _strategy(lookback_bars=5)
        for i in range(5):
            result = s.on_bar(_features(
                range_pct=0.5,
                rel_volume_1m=3.0,  # high volume but no break
                l2_imbalance=0.3,
            ))
        assert result is None


# ---------------------------------------------------------------------------
# AC2: volatility_lockout checked FIRST (even if break is recorded)
# ---------------------------------------------------------------------------

class TestVolatilityLockout:
    def test_wide_spread_blocks_signal(self):
        """Wide spread triggers lockout BEFORE break evaluation."""
        s = _strategy()
        # Feed a valid high-vol break first
        _feed_break_then_retest(s, break_range_pct=1.5, break_rel_volume=3.0,
                                retest_mark_px=101.0, lookback_bars=4)
        # Now call with wide spread → locked out
        result = s.on_bar(_features(
            mark_px=101.05,
            range_pct=0.99,
            l2_imbalance=0.3,
            spread_bps=25.0,  # > spread_bps_lockout (20.0)
        ))
        assert result is None

    def test_lockout_does_not_accumulate_break_history(self):
        """A break bar during lockout (wide spread) must NOT arm the strategy."""
        s = _strategy()
        # Feed break bar with lockout active
        s.on_bar(_features(
            range_pct=1.5,
            rel_volume_1m=3.0,
            spread_bps=25.0,  # lockout
            l2_imbalance=0.0,
        ))
        # Subsequent retest without lockout — should NOT get a signal because
        # the break was during lockout and must have been skipped
        result = s.on_bar(_features(
            mark_px=101.05,
            range_pct=0.99,
            l2_imbalance=0.3,
        ))
        assert result is None


# ---------------------------------------------------------------------------
# AC3/AC5: Happy path LONG — up-break then retest with positive imbalance
# ---------------------------------------------------------------------------

class TestHappyPathLong:
    def test_long_signal_on_upbreak_retest(self):
        """High-vol up-break then retest near range_high → LONG Signal."""
        s = _strategy(lookback_bars=5)
        # range_high=101.0. Break: range_pct=1.5 (close above range_high), rel_vol=3.0.
        # Retest: mark_px=101.05 ≈ range_high (within 15 bps of 101.0 → 101 × 15/10000 = 0.1515).
        sig = _feed_break_then_retest(
            s,
            break_range_pct=1.5,
            break_rel_volume=3.0,
            retest_mark_px=101.05,   # near range_high=101.0 (within retest band)
            range_high=101.0,
            range_low=99.0,
            retest_l2_imbalance=0.3,
        )
        assert sig is not None
        assert sig.side == Side.LONG

    def test_long_setup_id(self):
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=101.05, retest_l2_imbalance=0.3,
        )
        assert sig is not None
        assert sig.setup_id == SETUP_ID_EXPECTED

    def test_long_stop_px_set_below_range_high(self):
        """stop_px must be set; for a long (up-break) it should be < range_high."""
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=101.05, range_high=101.0,
            retest_l2_imbalance=0.3,
        )
        assert sig is not None
        assert sig.stop_px is not None
        assert sig.stop_px < 101.0  # stop below the broken level for a LONG

    def test_long_rationale_set(self):
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=101.05, retest_l2_imbalance=0.3,
        )
        assert sig is not None
        assert sig.rationale != ""

    def test_long_management_profile_from_config(self):
        """management_profile resolved from config management_profiles."""
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=101.05, retest_l2_imbalance=0.3,
        )
        assert sig is not None
        assert sig.management_profile is not None
        assert sig.management_profile.stop_style == "ratchet"

    def test_long_entry_conditions_populated(self):
        """entry_conditions must be a non-empty list (M2.3 diagnostic)."""
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=101.05, retest_l2_imbalance=0.3,
        )
        assert sig is not None
        assert sig.entry_conditions is not None
        assert len(sig.entry_conditions) > 0
        assert all(c.met for c in sig.entry_conditions)

    def test_long_confidence_from_config(self):
        s = _strategy(lookback_bars=5, confidence=0.70)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=101.05, retest_l2_imbalance=0.3,
        )
        assert sig is not None
        assert sig.confidence == pytest.approx(0.70)


# ---------------------------------------------------------------------------
# AC3/AC5: Happy path SHORT — down-break then retest with negative imbalance
# ---------------------------------------------------------------------------

class TestHappyPathShort:
    def test_short_signal_on_downbreak_retest(self):
        """High-vol down-break then retest near range_low → SHORT Signal."""
        s = _strategy(lookback_bars=5)
        # range_low=99.0. Break: range_pct=-0.5 (close below range_low).
        # Retest: mark_px=98.95 ≈ range_low (within 15 bps of 99.0 → 99 × 15/10000 = 0.1485).
        sig = _feed_break_then_retest(
            s,
            break_range_pct=-0.5,
            break_rel_volume=3.0,
            retest_mark_px=98.95,
            range_high=101.0,
            range_low=99.0,
            retest_l2_imbalance=-0.3,
        )
        assert sig is not None
        assert sig.side == Side.SHORT

    def test_short_stop_px_above_range_low(self):
        """For a short (down-break), stop_px must be > range_low (buffer above the level)."""
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=-0.5, break_rel_volume=3.0,
            retest_mark_px=98.95, range_low=99.0,
            retest_l2_imbalance=-0.3,
        )
        assert sig is not None
        assert sig.stop_px is not None
        assert sig.stop_px > 99.0  # stop above the broken level for a SHORT

    def test_short_setup_id(self):
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=-0.5, break_rel_volume=3.0,
            retest_mark_px=98.95, retest_l2_imbalance=-0.3,
        )
        assert sig is not None
        assert sig.setup_id == SETUP_ID_EXPECTED

    def test_short_no_long_on_downbreak(self):
        """A down-break with negative imbalance must ONLY produce SHORT, never LONG."""
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=-0.5, break_rel_volume=3.0,
            retest_mark_px=98.95, retest_l2_imbalance=-0.3,
        )
        assert sig is None or sig.side == Side.SHORT


# ---------------------------------------------------------------------------
# AC4: Low-volume break does NOT arm the entry
# ---------------------------------------------------------------------------

class TestLowVolumeBreak:
    def test_low_volume_break_never_arms(self):
        """rel_volume_1m < rel_volume_min on the break bar → strategy never arms → None."""
        s = _strategy(rel_volume_min=1.8, lookback_bars=5)
        sig = _feed_break_then_retest(
            s,
            break_range_pct=1.5,       # valid break direction
            break_rel_volume=1.5,       # BELOW rel_volume_min (1.8) → low-volume break
            retest_mark_px=101.05,
            retest_l2_imbalance=0.3,
        )
        assert sig is None

    def test_low_volume_threshold_boundary(self):
        """rel_volume_1m exactly at rel_volume_min (1.8) — boundary: still arms?"""
        s = _strategy(rel_volume_min=1.8, lookback_bars=5)
        # Exactly at threshold: the test checks the boundary. The high-vol qualifier
        # uses >=, so at exactly 1.8 it SHOULD arm. This test documents the decision.
        sig = _feed_break_then_retest(
            s,
            break_range_pct=1.5,
            break_rel_volume=1.8,       # exactly at rel_volume_min
            retest_mark_px=101.05,
            retest_l2_imbalance=0.3,
        )
        assert sig is not None  # >= threshold → arms

    def test_high_volume_break_does_arm(self):
        """Contrasting case: high-volume break → entry armed → Signal."""
        s = _strategy(rel_volume_min=1.8, lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=2.5,
            retest_mark_px=101.05, retest_l2_imbalance=0.3,
        )
        assert sig is not None


# ---------------------------------------------------------------------------
# AC3: No signal without a prior break in lookback_bars
# ---------------------------------------------------------------------------

class TestNoBrior:
    def test_retest_without_prior_break_returns_none(self):
        """Price near range_high but no prior high-vol break → None."""
        s = _strategy(lookback_bars=5)
        # All bars have range_pct within range (no break recorded)
        for _ in range(5):
            result = s.on_bar(_features(
                mark_px=101.05,
                range_pct=0.99,    # near top but NOT a break (< 1.0)
                rel_volume_1m=3.0,
                l2_imbalance=0.3,
            ))
        assert result is None

    def test_break_expired_after_lookback(self):
        """A break older than lookback_bars should no longer arm entries."""
        s = _strategy(lookback_bars=3)
        # Feed break bar
        s.on_bar(_features(range_pct=1.5, rel_volume_1m=3.0, l2_imbalance=0.0))
        # Feed more bars than lookback to expire the break record
        for i in range(5):
            s.on_bar(_features(range_pct=0.5, rel_volume_1m=1.0,
                               updated_ts_ms=1_700_000_000_000 + (i + 1) * 1000))
        # Now retest — break should be expired
        result = s.on_bar(_features(
            mark_px=101.05,
            range_pct=0.99,
            l2_imbalance=0.3,
            updated_ts_ms=1_700_000_000_000 + 6_000,
        ))
        assert result is None


# ---------------------------------------------------------------------------
# AC3: Fail-safe — missing/None features → None, no raise
# ---------------------------------------------------------------------------

class TestFailSafe:
    def test_none_range_high_on_bar_returns_none(self):
        s = _strategy()
        result = s.on_bar(_features(range_high=None))
        assert result is None

    def test_none_l2_imbalance_after_break_returns_none(self):
        """After a valid break, missing l2_imbalance on retest → None (fail-safe)."""
        s = _strategy(lookback_bars=5)
        # Arm break
        s.on_bar(_features(range_pct=1.5, rel_volume_1m=3.0, l2_imbalance=0.0))
        for i in range(3):
            s.on_bar(_features(range_pct=0.5, rel_volume_1m=1.0,
                               updated_ts_ms=1_700_000_000_000 + (i + 1) * 1000))
        # Retest with None imbalance
        result = s.on_bar(_features(mark_px=101.05, range_pct=0.99,
                                    l2_imbalance=None))
        assert result is None

    def test_none_rel_volume_on_break_bar_returns_none(self):
        """Missing rel_volume on a break bar → treat as insufficient volume → None."""
        s = _strategy(lookback_bars=5)
        s.on_bar(_features(range_pct=1.5, rel_volume_1m=None, l2_imbalance=0.0))
        result = s.on_bar(_features(mark_px=101.05, range_pct=0.99, l2_imbalance=0.3))
        assert result is None

    def test_completely_empty_features_no_raise(self):
        """Empty dict must never raise."""
        s = _strategy()
        result = s.on_bar({})
        assert result is None


# ---------------------------------------------------------------------------
# AC5: Direction gating — imbalance must confirm break direction
# ---------------------------------------------------------------------------

class TestDirectionGate:
    def test_wrong_imbalance_sign_blocks_long(self):
        """Up-break retest but l2_imbalance < 0 → None (bears dominating, not confirming)."""
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=101.05, retest_l2_imbalance=-0.3,  # wrong sign
        )
        assert sig is None

    def test_wrong_imbalance_sign_blocks_short(self):
        """Down-break retest but l2_imbalance > 0 → None."""
        s = _strategy(lookback_bars=5)
        sig = _feed_break_then_retest(
            s, break_range_pct=-0.5, break_rel_volume=3.0,
            retest_mark_px=98.95, retest_l2_imbalance=0.3,  # wrong sign
        )
        assert sig is None

    def test_neutral_imbalance_blocks(self):
        """Neutral imbalance (< imbalance_min) blocks signal."""
        s = _strategy(lookback_bars=5, imbalance_min=0.05)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=101.05, retest_l2_imbalance=0.03,  # < imbalance_min
        )
        assert sig is None

    def test_retest_too_far_returns_none(self):
        """Price far from the broken level (outside retest_band_bps) → None."""
        s = _strategy(lookback_bars=5, retest_band_bps=15.0)
        # range_high=101.0, retest at 100.0 = 99 bps away, well outside 15 bps band
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=100.0, range_high=101.0,  # 100 bps away
            retest_l2_imbalance=0.3,
        )
        assert sig is None


# ---------------------------------------------------------------------------
# ATR-fraction retest band (fix-hl-timeframe-aware-strategy-params)
# ---------------------------------------------------------------------------

class TestAtrFractionRetestBand:
    def test_1m_scale_reproduces_15bps_floor(self):
        """Tiny/absent ATR → floor governs → the legacy 15 bps behavior (regression)."""
        s = _strategy(lookback_bars=5)
        # range_high=101.0; floor band = 15 bps ≈ 0.1515. Retest 50 bps away (100.495)
        # must be REJECTED at 1m scale (atr_1m absent → floor).
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=3.0,
            retest_mark_px=100.495, range_high=101.0,  # ~50 bps below the level
            retest_l2_imbalance=0.3,
        )
        assert sig is None

    def test_daily_scale_atr_widens_band(self):
        """A daily-scale ATR% widens the band so a ~50 bps retest now PASSES."""
        # atr_1m=3.0 on price ~101 → atr_pct ≈ 297 bps; band = 0.25 × 297 ≈ 74 bps.
        # Price-action mode (as the daily backtest runs) → no volatility lockout on
        # the daily-scale ATR. The break bar and retest bar both carry that ATR.
        s = _strategy(lookback_bars=5, require_microstructure_gates=False)
        s.on_bar(_features(
            mark_px=101.5, range_high=101.0, range_low=99.0,
            range_pct=1.5, rel_volume_1m=3.0, l2_imbalance=0.0, atr_1m=3.0,
        ))
        for i in range(3):
            s.on_bar(_features(
                range_high=101.0, range_low=99.0, range_pct=0.5,
                rel_volume_1m=1.0, atr_1m=3.0,
                updated_ts_ms=1_700_000_000_000 + (i + 1) * 1_000,
            ))
        sig = s.on_bar(_features(
            mark_px=100.495, range_high=101.0, range_low=99.0,  # ~50 bps below level
            range_pct=0.5, rel_volume_1m=1.0, l2_imbalance=0.3, atr_1m=3.0,
            updated_ts_ms=1_700_000_000_000 + 5_000,
        ))
        assert sig is not None
        assert sig.side == Side.LONG

    def test_floor_overrides_when_wider_than_atr_term(self):
        """A custom floor wider than the ATR term still governs (max semantics)."""
        s = _strategy(
            lookback_bars=5, retest_band_bps_floor=80.0, k_retest=0.25,
            require_microstructure_gates=False,
        )
        # atr_1m=0.5 on ~101 → atr_pct ≈ 49.5 bps; k×atr ≈ 12.4 bps < 80 floor.
        # 70 bps retest passes only because the floor is 80 bps.
        s.on_bar(_features(
            mark_px=101.5, range_high=101.0, range_pct=1.5,
            rel_volume_1m=3.0, l2_imbalance=0.0, atr_1m=0.5,
        ))
        for i in range(3):
            s.on_bar(_features(range_pct=0.5, rel_volume_1m=1.0, atr_1m=0.5,
                               updated_ts_ms=1_700_000_000_000 + (i + 1) * 1_000))
        sig = s.on_bar(_features(
            mark_px=100.293, range_high=101.0,  # ~70 bps below the level
            range_pct=0.5, rel_volume_1m=1.0, l2_imbalance=0.3, atr_1m=0.5,
            updated_ts_ms=1_700_000_000_000 + 5_000,
        ))
        assert sig is not None


class TestTimeframeRelVolume:
    def test_daily_overlay_raises_rel_volume_min(self):
        """The 1d timeframe overlay lifts rel_volume_min; a 1.9× break no longer arms."""
        cfg = _config(
            lookback_bars=5,
            bar_interval="1d",
            timeframe_params={"1d": {SETUP_ID_EXPECTED: {"rel_volume_min": 2.2}}},
        )
        s = AbrupteOntsnappingStrategy(cfg)
        # 1.9× clears the 1.8 default but NOT the 2.2 daily floor → never arms.
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=1.9,
            retest_mark_px=101.05, retest_l2_imbalance=0.3,
        )
        assert sig is None

    def test_live_1m_keeps_default_rel_volume_min(self):
        """1m bar_interval is a no-op overlay → the 1.8 default still arms at 1.9×."""
        cfg = _config(
            lookback_bars=5,
            bar_interval="1m",
            timeframe_params={"1d": {SETUP_ID_EXPECTED: {"rel_volume_min": 2.2}}},
        )
        s = AbrupteOntsnappingStrategy(cfg)
        sig = _feed_break_then_retest(
            s, break_range_pct=1.5, break_rel_volume=1.9,
            retest_mark_px=101.05, retest_l2_imbalance=0.3,
        )
        assert sig is not None


# ---------------------------------------------------------------------------
# AC7: Registration — @register and build_enabled
# ---------------------------------------------------------------------------

class TestRegistration:
    def test_setup_id_constant_matches_expected(self):
        assert SETUP_ID == SETUP_ID_EXPECTED

    def test_is_registered(self):
        """get(SETUP_ID) must resolve without error."""
        assert get(SETUP_ID) is AbrupteOntsnappingStrategy

    def test_meta_declares_apa_family(self):
        meta = get_meta(SETUP_ID)
        assert isinstance(meta, StrategyMeta)
        assert meta.family == "apa"
        assert meta.setup_id == SETUP_ID

    def test_meta_valid_regimes_include_trending_and_volatile(self):
        meta = get_meta(SETUP_ID)
        from strategy.regime_classifier import REGIME_TRENDING, REGIME_VOLATILE
        assert REGIME_TRENDING in meta.valid_regimes
        assert REGIME_VOLATILE in meta.valid_regimes

    def test_meta_capital_pct_set(self):
        meta = get_meta(SETUP_ID)
        assert 0.0 < meta.capital_pct <= 1.0

    def test_build_enabled_includes_when_in_strategies_enabled(self):
        """build_enabled must instantiate AbrupteOntsnappingStrategy when listed."""
        config = {
            **_BASE_CONFIG,
            "strategies_enabled": [SETUP_ID],
        }
        built = build_enabled(config)
        assert len(built) == 1
        assert isinstance(built[0], AbrupteOntsnappingStrategy)

    def test_build_enabled_excludes_when_not_listed(self):
        """build_enabled must NOT instantiate it when absent from strategies_enabled."""
        config = {
            **_BASE_CONFIG,
            "strategies_enabled": [],
        }
        built = build_enabled(config)
        assert not any(isinstance(b, AbrupteOntsnappingStrategy) for b in built)


# ---------------------------------------------------------------------------
# AC8: Allocator wiring — setup_id known in _ALL_KNOWN_SETUPS + DEFAULT_FAMILIES
# ---------------------------------------------------------------------------

class TestAllocatorWiring:
    def test_in_all_known_setups(self):
        """hl_abrupte_ontsnapping is PRUNED (Phase P 2026-06-23) — must NOT be in _ALL_KNOWN_SETUPS.

        The original intent of this test was "allocator veto prevention" — ensuring
        the setup_id was registered so the allocator could mark it inactive rather than
        ignoring it.  After Phase P the setup is explicitly excluded from the known pool
        (dormant via strategies_enabled, not via unknown-id fall-through).
        """
        from allocator.deterministic import _ALL_KNOWN_SETUPS
        assert SETUP_ID_EXPECTED not in _ALL_KNOWN_SETUPS, (
            "hl_abrupte_ontsnapping was PRUNED in Phase P — it must NOT be in _ALL_KNOWN_SETUPS. "
            "To re-enable, add it back here + to strategies_enabled + allocator_regime_rules."
        )

    def test_in_default_families(self):
        """DEFAULT_FAMILIES must map hl_abrupte_ontsnapping to 'apa'."""
        from allocator.families import DEFAULT_FAMILIES
        assert SETUP_ID_EXPECTED in DEFAULT_FAMILIES
        assert DEFAULT_FAMILIES[SETUP_ID_EXPECTED] == "apa"

    def test_allocator_does_not_veto_in_trending_regime(self):
        """compute_allocation with TRENDING regime → setup is active, not inactive."""
        from allocator.deterministic import compute_allocation
        config = {
            "allocator_regime_rules": {
                "TRENDING": [SETUP_ID_EXPECTED],
                "RANGE": [],
                "VOLATILE": [],
                "unknown": [SETUP_ID_EXPECTED],
            },
            "allocator_min_weight_share_of_equal": 0.25,
            "allocator_max_concurrent_strategies": 4,
            "allocator_family_overrides": {},
            "allocator_tilt_min_multiplier": 0.5,
            "allocator_tilt_max_multiplier": 1.5,
            "allocator_min_sample": 10,
        }
        result = compute_allocation(
            regime_by_symbol={"BTC": "TRENDING"},
            metrics={},
            config=config,
            ts_ms=1_700_000_000_000,
        )
        assert result.is_active(SETUP_ID_EXPECTED), (
            f"{SETUP_ID_EXPECTED!r} should be active in TRENDING regime; "
            f"active_setups={result.active_setups}"
        )
