"""Unit tests for De Onderbreking — DoopieCash APA trend-interruption plugin (Snag #49).

Entry model (trend-interruption continuation):
  1. Trend context: is_trend (ADX) AND EMA9 > EMA21 alignment.
  2. Smooth impulse: >= impulse_candles consecutive closes in trend direction.
  3. Interruption (stutter): interrupt_candles counter-move in the opposite direction.
  4. Resumption: latest close turns back in trend direction, l2_imbalance confirms.
  5. Entry in the trend direction; stop_px just beyond the interruption extreme.

The KEY DISCRIMINATOR: pure momentum with NO stutter does NOT fire. This plugin
is for the stutter-then-resume shape, not raw momentum (that is trend_continuation).

Acceptance criteria (all must be covered by a failing→passing test):
  AC1. Returns None during warmup (< impulse_candles + interrupt_candles + 1 closes).
  AC2. volatility_lockout() checked first; True → None.
  AC3. Returns Signal only when trend context + smooth impulse + interruption +
       resumption all hold; otherwise None. Never raises.
  AC4. LONG only in up-trend interruption, SHORT only in down-trend interruption.
       Signal.side matches the trend direction and l2_imbalance sign.
  AC5. Pure momentum (no interruption stutter) does NOT fire — that is
       trend_continuation's job. The interruption is the mandatory feature.
  AC6. Enriched Signal: setup_id="hl_onderbreking", confidence from config,
       management_profile from config, stop_px set (beyond interruption extreme),
       rationale + entry_conditions populated.
  AC7. Registered via @register; built by build_enabled when in strategies_enabled;
       zero kernel change. Allocator marks it active in its regime.
"""

from __future__ import annotations

import pytest

from domain.types import Side
from strategy.meta import StrategyMeta
from strategy.plugins.onderbreking import (
    SETUP_ID,
    OnderbrekingStrategy,
)
from strategy.registry import build_enabled, get, get_meta

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SETUP_ID_EXPECTED = "hl_onderbreking"

_BASE_CONFIG = {
    "onderbreking_impulse_candles": 3,
    "onderbreking_interrupt_candles": 2,
    "imbalance_min": 0.05,
    "confidence": 0.65,
    "default_size": 1.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
    "management_profiles": {
        SETUP_ID_EXPECTED: {"stop_style": "ratchet", "tp_split": "30_30_40"},
    },
}


def _config(**overrides) -> dict:
    base = dict(_BASE_CONFIG)
    base.update(overrides)
    return base


def _strategy(**overrides) -> OnderbrekingStrategy:
    return OnderbrekingStrategy(_config(**overrides))


def _features(
    *,
    mark_px: float = 100.0,
    ema9_5m: float | None = 105.0,   # ema9 > ema21 by default (uptrend aligned)
    ema21_5m: float | None = 100.0,
    adx_1m: float | None = 30.0,    # above adx_trend_min (25.0) → is_trend
    l2_imbalance: float | None = 0.2,
    spread_bps: float = 2.0,
    atr_1m: float | None = None,
    oracle_px: float | None = 100.0,
    symbol: str = "BTC",
    updated_ts_ms: int = 1_700_000_000_000,
) -> dict:
    """Minimal feature snapshot for no-lockout, trend-aligned scenario."""
    return {
        "mark_px": mark_px,
        "oracle_px": oracle_px,
        "ema9_5m": ema9_5m,
        "ema21_5m": ema21_5m,
        "adx_1m": adx_1m,
        "l2_imbalance": l2_imbalance,
        "spread_bps": spread_bps,
        "atr_1m": atr_1m,
        "symbol": symbol,
        "updated_ts_ms": updated_ts_ms,
    }


def _feed_uptrend_interruption_then_resumption(
    s: OnderbrekingStrategy,
    *,
    base_price: float = 100.0,
    impulse_candles: int = 3,
    interrupt_candles: int = 2,
    imbalance: float = 0.2,
    ema9: float = 105.0,
    ema21: float = 100.0,
    adx: float = 30.0,
) -> object:
    """Feed: (impulse_candles+1) rising bars (= impulse_candles up-steps)
    → (interrupt_candles+1) bars falling (= interrupt_candles down-steps, stutter)
    → 1 rising close (resumption).

    NOTE: impulse_candles counts UP-STEPS (transitions), not bars. To get
    impulse_candles steps we need impulse_candles+1 bars. Same for interrupt.
    The stutter segment in the deque = (interrupt_candles+1) values including
    the pivot at the top.

    Returns (Signal or None, interrupt_low) from the final resumption call.
    """
    # Impulse phase: feed (impulse_candles+1) bars to get (impulse_candles) up-steps
    price = base_price
    n_impulse_bars = impulse_candles + 1
    for i in range(n_impulse_bars):
        price += 1.0
        s.on_bar(_features(
            mark_px=price,
            ema9_5m=ema9,
            ema21_5m=ema21,
            adx_1m=adx,
            l2_imbalance=imbalance,
            updated_ts_ms=1_700_000_000_000 + i * 1_000,
        ))

    # Interruption phase: feed (interrupt_candles) bars falling, plus the pivot
    # is already in the deque (the last impulse bar). So we feed interrupt_candles
    # bars going DOWN to get interrupt_candles down-steps.
    for j in range(interrupt_candles):
        price -= 0.5
        s.on_bar(_features(
            mark_px=price,
            ema9_5m=ema9,
            ema21_5m=ema21,
            adx_1m=adx,
            l2_imbalance=imbalance,
            updated_ts_ms=1_700_000_000_000 + (n_impulse_bars + j) * 1_000,
        ))

    interrupt_low = price  # the low of the interruption = stop reference for LONG

    # Resumption bar: one close back in the trend direction
    price += 1.5
    return s.on_bar(_features(
        mark_px=price,
        ema9_5m=ema9,
        ema21_5m=ema21,
        adx_1m=adx,
        l2_imbalance=imbalance,
        updated_ts_ms=1_700_000_000_000 + (n_impulse_bars + interrupt_candles) * 1_000,
    )), interrupt_low


def _feed_downtrend_interruption_then_resumption(
    s: OnderbrekingStrategy,
    *,
    base_price: float = 100.0,
    impulse_candles: int = 3,
    interrupt_candles: int = 2,
    imbalance: float = -0.2,
    ema9: float = 95.0,
    ema21: float = 100.0,
    adx: float = 30.0,
) -> object:
    """Feed: (impulse_candles+1) falling bars → (interrupt_candles) rising bars
    (the stutter) → 1 falling close (resumption).

    Returns (Signal or None, interrupt_high) from the final resumption call.
    """
    # Impulse phase: feed (impulse_candles+1) bars to get impulse_candles down-steps
    price = base_price
    n_impulse_bars = impulse_candles + 1
    for i in range(n_impulse_bars):
        price -= 1.0
        s.on_bar(_features(
            mark_px=price,
            ema9_5m=ema9,
            ema21_5m=ema21,
            adx_1m=adx,
            l2_imbalance=imbalance,
            updated_ts_ms=1_700_000_000_000 + i * 1_000,
        ))

    # Interruption phase: feed interrupt_candles bars going UP
    for j in range(interrupt_candles):
        price += 0.5
        s.on_bar(_features(
            mark_px=price,
            ema9_5m=ema9,
            ema21_5m=ema21,
            adx_1m=adx,
            l2_imbalance=imbalance,
            updated_ts_ms=1_700_000_000_000 + (n_impulse_bars + j) * 1_000,
        ))

    interrupt_high = price  # the high of the stutter bounce = stop reference for SHORT

    # Resumption bar: one close back in the trend direction (falling)
    price -= 1.5
    return s.on_bar(_features(
        mark_px=price,
        ema9_5m=ema9,
        ema21_5m=ema21,
        adx_1m=adx,
        l2_imbalance=imbalance,
        updated_ts_ms=1_700_000_000_000 + (n_impulse_bars + interrupt_candles) * 1_000,
    )), interrupt_high


# ---------------------------------------------------------------------------
# AC1: Warmup — None when not enough closes
# ---------------------------------------------------------------------------

class TestWarmup:
    def test_zero_bars_returns_none(self):
        """Zero bars fed → no signal."""
        s = _strategy()
        # Don't feed anything; just check that any call returns None trivially
        result = s.on_bar(_features())
        assert result is None

    def test_too_few_bars_returns_none(self):
        """Fewer than impulse + interrupt + 1 bars → warmup, None."""
        s = _strategy(onderbreking_impulse_candles=3, onderbreking_interrupt_candles=2)
        # Need at least 3+2+1=6 bars for a complete pattern; feed only 4
        for i in range(4):
            result = s.on_bar(_features(
                mark_px=100.0 + i,
                updated_ts_ms=1_700_000_000_000 + i * 1_000,
            ))
        # Last bar should still be None (not enough history)
        assert result is None

    def test_none_mark_px_returns_none(self):
        """Missing mark_px → None (no close to accumulate)."""
        s = _strategy()
        result = s.on_bar(_features(mark_px=None))  # type: ignore[arg-type]
        assert result is None

    def test_completely_empty_features_no_crash(self):
        """Empty dict must never raise and must return None."""
        s = _strategy()
        result = s.on_bar({})
        assert result is None


# ---------------------------------------------------------------------------
# AC2: volatility_lockout checked FIRST
# ---------------------------------------------------------------------------

class TestVolatilityLockout:
    def test_wide_spread_blocks_signal(self):
        """Wide spread triggers lockout before any pattern evaluation."""
        s = _strategy()
        # Feed a valid full pattern first
        _feed_uptrend_interruption_then_resumption(s)
        # Now send a bar with wide spread — must return None
        result = s.on_bar(_features(spread_bps=25.0))  # > 20.0 spread_bps_lockout
        assert result is None

    def test_lockout_checked_before_impulse(self):
        """Even during the impulse phase, lockout takes priority."""
        s = _strategy()
        # Send only the first impulse bar, but with lockout
        result = s.on_bar(_features(spread_bps=25.0, mark_px=101.0))
        assert result is None


# ---------------------------------------------------------------------------
# AC3/AC4: Happy path LONG — up-impulse → interruption → resumption → LONG Signal
# ---------------------------------------------------------------------------

class TestHappyPathLong:
    def test_long_signal_on_uptrend_interruption_resumption(self):
        """Full up-impulse + dip (interruption) + resume → LONG Signal."""
        s = _strategy()
        sig, _ = _feed_uptrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.side == Side.LONG

    def test_long_setup_id(self):
        s = _strategy()
        sig, _ = _feed_uptrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.setup_id == SETUP_ID_EXPECTED

    def test_long_stop_px_below_interruption_low(self):
        """stop_px must be set and below the interruption low for a LONG."""
        s = _strategy()
        sig, interrupt_low = _feed_uptrend_interruption_then_resumption(s, interrupt_candles=2)
        assert sig is not None
        assert sig.stop_px is not None
        assert sig.stop_px < interrupt_low, (
            f"stop_px={sig.stop_px} should be below interrupt_low={interrupt_low}"
        )

    def test_long_rationale_set(self):
        s = _strategy()
        sig, _ = _feed_uptrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.rationale != ""

    def test_long_management_profile_from_config(self):
        """management_profile resolved from config; ratchet + 30_30_40 for continuation."""
        s = _strategy()
        sig, _ = _feed_uptrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.management_profile is not None
        assert sig.management_profile.stop_style == "ratchet"

    def test_long_entry_conditions_populated(self):
        """entry_conditions must be non-empty list with all conditions met."""
        s = _strategy()
        sig, _ = _feed_uptrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.entry_conditions is not None
        assert len(sig.entry_conditions) > 0
        assert all(c.met for c in sig.entry_conditions)

    def test_long_confidence_from_config(self):
        s = _strategy(confidence=0.70)
        sig, _ = _feed_uptrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.confidence == pytest.approx(0.70)

    def test_long_targets_empty(self):
        """targets must be [] — risk agent's target planner handles TPs."""
        s = _strategy()
        sig, _ = _feed_uptrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.targets == []


# ---------------------------------------------------------------------------
# AC3/AC4: Happy path SHORT — down-impulse → interruption → resumption → SHORT
# ---------------------------------------------------------------------------

class TestHappyPathShort:
    def test_short_signal_on_downtrend_interruption_resumption(self):
        """Full down-impulse + bounce (interruption) + resume down → SHORT Signal."""
        s = _strategy()
        sig, _ = _feed_downtrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.side == Side.SHORT

    def test_short_setup_id(self):
        s = _strategy()
        sig, _ = _feed_downtrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.setup_id == SETUP_ID_EXPECTED

    def test_short_stop_px_above_interruption_high(self):
        """stop_px for a SHORT must be above the interruption high."""
        s = _strategy()
        sig, interrupt_high = _feed_downtrend_interruption_then_resumption(s, interrupt_candles=2)
        assert sig is not None
        assert sig.stop_px is not None
        assert sig.stop_px > interrupt_high, (
            f"stop_px={sig.stop_px} should be above interrupt_high={interrupt_high}"
        )

    def test_short_rationale_set(self):
        s = _strategy()
        sig, _ = _feed_downtrend_interruption_then_resumption(s)
        assert sig is not None
        assert sig.rationale != ""

    def test_short_no_long_on_downtrend(self):
        """A downtrend interruption can ONLY produce SHORT, never LONG."""
        s = _strategy()
        sig, _ = _feed_downtrend_interruption_then_resumption(s)
        assert sig is None or sig.side == Side.SHORT


# ---------------------------------------------------------------------------
# AC5: Pure momentum (no interruption) does NOT fire — key discriminator
# ---------------------------------------------------------------------------

class TestPureMomentumDoesNotFire:
    def test_pure_upward_momentum_no_stutter_returns_none(self):
        """Continuous rising closes with no interruption → None (not this strategy's job).

        This is the key AC5 test. hl_trend_continuation handles pure momentum;
        hl_onderbreking only fires after a stutter-then-resume shape.
        """
        s = _strategy(onderbreking_impulse_candles=3, onderbreking_interrupt_candles=2)
        # Feed 10 bars of continuous upward momentum (no dip/counter-move)
        price = 100.0
        result = None
        for i in range(10):
            price += 1.0
            result = s.on_bar(_features(
                mark_px=price,
                ema9_5m=105.0,
                ema21_5m=100.0,
                adx_1m=30.0,
                l2_imbalance=0.2,
                updated_ts_ms=1_700_000_000_000 + i * 1_000,
            ))
        # Pure upward momentum with no counter-move should NOT fire
        assert result is None, (
            "Pure momentum without an interruption stutter must return None; "
            f"got side={result.side if result else None}"
        )

    def test_pure_downward_momentum_no_stutter_returns_none(self):
        """Continuous falling closes with no interruption → None."""
        s = _strategy(onderbreking_impulse_candles=3, onderbreking_interrupt_candles=2)
        price = 100.0
        result = None
        for i in range(10):
            price -= 1.0
            result = s.on_bar(_features(
                mark_px=price,
                ema9_5m=95.0,
                ema21_5m=100.0,
                adx_1m=30.0,
                l2_imbalance=-0.2,
                updated_ts_ms=1_700_000_000_000 + i * 1_000,
            ))
        assert result is None, (
            "Pure downward momentum without interruption stutter must return None"
        )

    def test_single_bar_counter_move_is_detected(self):
        """A 1-bar interruption (interrupt_candles=1) within a trend IS detected."""
        # Set interrupt_candles=1 so a 1-bar stutter triggers
        s = _strategy(onderbreking_impulse_candles=3, onderbreking_interrupt_candles=1)
        sig, _ = _feed_uptrend_interruption_then_resumption(
            s, impulse_candles=3, interrupt_candles=1
        )
        assert sig is not None, (
            "With interrupt_candles=1, a single-bar counter-move should trigger the pattern"
        )


# ---------------------------------------------------------------------------
# AC3: Conditions that block the signal
# ---------------------------------------------------------------------------

class TestBlockingConditions:
    def test_counter_trend_ema_blocks_long(self):
        """ema9 < ema21 during an apparent up-move → counter-trend → None for LONG."""
        s = _strategy()
        # Feed impulse with bearish EMA alignment
        sig, _ = _feed_uptrend_interruption_then_resumption(
            s,
            ema9=98.0,    # ema9 < ema21 → bearish alignment, not bullish
            ema21=100.0,
        )
        assert sig is None

    def test_counter_trend_ema_blocks_short(self):
        """ema9 > ema21 during an apparent down-move → counter-trend → None for SHORT."""
        s = _strategy()
        sig, _ = _feed_downtrend_interruption_then_resumption(
            s,
            ema9=105.0,   # ema9 > ema21 → bullish alignment, not bearish
            ema21=100.0,
        )
        assert sig is None

    def test_neutral_imbalance_blocks_long(self):
        """l2_imbalance below imbalance_min → None for LONG."""
        s = _strategy(imbalance_min=0.05)
        sig, _ = _feed_uptrend_interruption_then_resumption(s, imbalance=0.02)
        assert sig is None

    def test_negative_imbalance_blocks_long(self):
        """Negative l2_imbalance during an uptrend pattern → None."""
        s = _strategy()
        sig, _ = _feed_uptrend_interruption_then_resumption(s, imbalance=-0.2)
        assert sig is None

    def test_positive_imbalance_blocks_short(self):
        """Positive l2_imbalance during a downtrend pattern → None."""
        s = _strategy()
        sig, _ = _feed_downtrend_interruption_then_resumption(s, imbalance=0.2)
        assert sig is None

    def test_low_adx_blocks_signal(self):
        """ADX below adx_trend_min (25.0) → is_trend=False → None."""
        s = _strategy()
        # Feed with adx=15 (range regime, not trending)
        sig, _ = _feed_uptrend_interruption_then_resumption(s, adx=15.0)
        assert sig is None

    def test_none_ema_returns_none(self):
        """Missing ema9_5m → trend alignment check fails → None."""
        s = _strategy()
        # Feed enough bars, but with no EMA values
        price = 100.0
        for i in range(8):
            price += 1.0 if i < 3 else (-0.5 if i < 5 else 1.5)
            result = s.on_bar(_features(
                mark_px=price,
                ema9_5m=None,   # missing EMA
                ema21_5m=100.0,
                adx_1m=30.0,
                l2_imbalance=0.2,
                updated_ts_ms=1_700_000_000_000 + i * 1_000,
            ))
        assert result is None


# ---------------------------------------------------------------------------
# AC3: Fail-safe — missing/None features → None, no raise
# ---------------------------------------------------------------------------

class TestFailSafe:
    def test_none_features_no_crash(self):
        s = _strategy()
        result = s.on_bar({"mark_px": None})
        assert result is None

    def test_none_l2_imbalance_returns_none(self):
        """After a valid pattern setup, missing l2_imbalance on resumption → None."""
        s = _strategy()
        # Feed the impulse + interruption
        price = 100.0
        for i in range(5):  # 3 impulse + 2 interrupt
            price += 1.0 if i < 3 else -0.5
            s.on_bar(_features(
                mark_px=price,
                l2_imbalance=0.2,
                updated_ts_ms=1_700_000_000_000 + i * 1_000,
            ))
        # Resumption bar with None imbalance
        result = s.on_bar(_features(
            mark_px=price + 1.0,
            l2_imbalance=None,  # fail-safe
        ))
        assert result is None

    def test_completely_empty_features_no_raise(self):
        """Empty dict must never raise."""
        s = _strategy()
        result = s.on_bar({})
        assert result is None

    def test_never_raises_on_arbitrary_input(self):
        """Arbitrary feature dicts must not raise."""
        s = _strategy()
        for _ in range(20):
            try:
                s.on_bar({"mark_px": "not_a_number"})
            except Exception as exc:  # noqa: BLE001
                pytest.fail(f"on_bar raised unexpectedly: {exc}")


# ---------------------------------------------------------------------------
# AC7: Registration — @register and build_enabled
# ---------------------------------------------------------------------------

class TestRegistration:
    def test_setup_id_constant_matches_expected(self):
        assert SETUP_ID == SETUP_ID_EXPECTED

    def test_is_registered(self):
        """get(SETUP_ID) must resolve without error."""
        assert get(SETUP_ID) is OnderbrekingStrategy

    def test_meta_declares_apa_family(self):
        meta = get_meta(SETUP_ID)
        assert isinstance(meta, StrategyMeta)
        assert meta.family == "apa"
        assert meta.setup_id == SETUP_ID

    def test_meta_valid_regimes_trending_only(self):
        """De Onderbreking is a trend-continuation — TRENDING-only (NOT VOLATILE)."""
        meta = get_meta(SETUP_ID)
        from strategy.regime_classifier import REGIME_TRENDING, REGIME_VOLATILE
        assert REGIME_TRENDING in meta.valid_regimes
        assert REGIME_VOLATILE not in meta.valid_regimes, (
            "Onderbreking is TRENDING-only; it must NOT declare VOLATILE in valid_regimes"
        )

    def test_meta_capital_pct_set(self):
        meta = get_meta(SETUP_ID)
        assert 0.0 < meta.capital_pct <= 1.0

    def test_build_enabled_includes_when_in_strategies_enabled(self):
        """build_enabled must instantiate OnderbrekingStrategy when listed."""
        config = {
            **_BASE_CONFIG,
            "strategies_enabled": [SETUP_ID],
        }
        built = build_enabled(config)
        assert len(built) == 1
        assert isinstance(built[0], OnderbrekingStrategy)

    def test_build_enabled_excludes_when_not_listed(self):
        """build_enabled must NOT instantiate it when absent from strategies_enabled."""
        config = {
            **_BASE_CONFIG,
            "strategies_enabled": [],
        }
        built = build_enabled(config)
        assert not any(isinstance(b, OnderbrekingStrategy) for b in built)


# ---------------------------------------------------------------------------
# AC7: Allocator wiring — setup_id known in _ALL_KNOWN_SETUPS + DEFAULT_FAMILIES
# ---------------------------------------------------------------------------

class TestAllocatorWiring:
    def test_in_all_known_setups(self):
        """hl_onderbreking is PRUNED (Phase P 2026-06-23) — must NOT be in _ALL_KNOWN_SETUPS.

        Original intent: ensure the allocator could mark it inactive (veto prevention).
        After Phase P the setup is excluded from the known pool entirely.
        """
        from allocator.deterministic import _ALL_KNOWN_SETUPS
        assert SETUP_ID_EXPECTED not in _ALL_KNOWN_SETUPS, (
            "hl_onderbreking was PRUNED in Phase P — it must NOT be in _ALL_KNOWN_SETUPS. "
            "To re-enable, add it back here + to strategies_enabled + allocator_regime_rules."
        )

    def test_in_default_families(self):
        """DEFAULT_FAMILIES must map hl_onderbreking to 'apa'."""
        from allocator.families import DEFAULT_FAMILIES
        assert SETUP_ID_EXPECTED in DEFAULT_FAMILIES
        assert DEFAULT_FAMILIES[SETUP_ID_EXPECTED] == "apa"

    def test_allocator_does_not_veto_in_trending_regime(self):
        """compute_allocation with TRENDING regime → setup is active."""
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

    def test_allocator_not_in_volatile_regime(self):
        """hl_onderbreking must NOT appear in the active dict in VOLATILE (trending-only, now PRUNED).

        Phase P 2026-06-23: onderbreking is removed from _ALL_KNOWN_SETUPS so it is absent
        from AllocationConfig.active entirely.  AllocationConfig.is_active() defaults to
        True for unknown IDs (safe-open), but the setup is never instantiated (removed from
        strategies_enabled) so the safe-open default has no effect in practice.

        This test verifies the pruned setup is absent from the allocation result rather than
        explicitly marked inactive.
        """
        from allocator.deterministic import compute_allocation
        config = {
            "allocator_regime_rules": {
                "TRENDING": [SETUP_ID_EXPECTED],
                "RANGE": [],
                "VOLATILE": [],  # NOT including onderbreking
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
            regime_by_symbol={"BTC": "VOLATILE"},
            metrics={},
            config=config,
            ts_ms=1_700_000_000_000,
        )
        # Pruned setup is absent from the active dict (not explicitly inactive — not tracked at all).
        assert SETUP_ID_EXPECTED not in result.active, (
            f"{SETUP_ID_EXPECTED!r} is PRUNED and must not appear in allocation active dict"
        )
