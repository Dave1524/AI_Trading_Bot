"""M1 — V-Reversal (DoopieCash APA sharp-reversal) — first book plugin.

V-Reversal trades the snap-back out of a sharp V (inverted V for shorts). It is
registered through the strategy registry (zero kernel changes to add it) and
expresses the APA confirmation checklist with the M1 condition vocabulary:

  3. trend alignment  — EMA(9) vs EMA(21)
  4. >= N candles in the impulse direction out of the V (consecutive_in_direction)
  + the V itself     — a descent (longs) that flips to a rising impulse

It maintains an internal rolling close series (like BreakoutStrategy) and returns
None during warmup. Mandatory volatility_lockout runs first. It declares a
StrategyMeta (family='apa') and emits an enriched Signal (rationale set).
"""

from __future__ import annotations

import pytest

from domain.types import Side
from strategy.meta import StrategyMeta
from strategy.plugins.v_reversal import SETUP_ID, VReversalStrategy
from strategy.registry import get, get_meta

from tests.unit.test_hl_strategies import make_features


def _config(**overrides) -> dict:
    base = {
        "v_reversal_impulse_candles": 3,
        "v_reversal_descent_candles": 3,
        "confidence": 0.62,
        "default_size": 1.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "management_profiles": {SETUP_ID: {"stop_style": "ratchet", "tp_split": "40_40_20"}},
    }
    base.update(overrides)
    return base


def _feed(strategy: VReversalStrategy, closes: list[float], **feature_overrides):
    """Feed a close series bar-by-bar; return the LAST on_bar result.

    Each bar sets mark_px to the close and supplies a non-locked-out, trend-aligned
    snapshot by default; override per-call with feature_overrides.
    """
    result = None
    defaults = dict(
        adx_1m=30.0,
        spread_bps=2.0,
        atr_1m=0.5,  # low enough that atr/px*1e4 stays under the 100bps vol lockout
        oracle_px=closes[-1] if closes else None,
        ema9_5m=101.0,
        ema21_5m=100.0,
        l2_imbalance=0.2,
        symbol="BTC",
    )
    defaults.update(feature_overrides)
    # One bar window per call: space snapshots by the default bar interval (60s)
    # so each close lands in a fresh bar bucket (snag #47 bar-close accumulation).
    for i, px in enumerate(closes):
        feats = make_features(**{**defaults, "mark_px": px, "oracle_px": px,
                                 "updated_ts_ms": 1_700_000_000_000 + i * 60_000})
        result = strategy.on_bar(feats)
    return result


# ---------------------------------------------------------------------------
# Registration (zero-kernel-change criterion)
# ---------------------------------------------------------------------------

def test_v_reversal_is_registered():
    assert get(SETUP_ID) is VReversalStrategy


def test_v_reversal_meta_declares_apa_family():
    meta = get_meta(SETUP_ID)
    assert isinstance(meta, StrategyMeta)
    assert meta.family == "apa"
    assert meta.setup_id == SETUP_ID
    assert 0.0 < meta.capital_pct <= 1.0


# ---------------------------------------------------------------------------
# Warmup safety
# ---------------------------------------------------------------------------

def test_returns_none_during_warmup():
    s = VReversalStrategy(_config())
    # too few bars to establish descent + impulse
    assert _feed(s, [100.0, 100.5]) is None


def test_all_none_features_no_crash_no_signal():
    s = VReversalStrategy(_config())
    assert s.on_bar(make_features()) is None


# ---------------------------------------------------------------------------
# The long V: sharp descent that snaps up with a 3-candle impulse
# ---------------------------------------------------------------------------

def test_long_v_fires_on_snapback_with_impulse():
    s = VReversalStrategy(_config())
    # descent 105->104->103->102 (the left wall of the V), then snap up
    # 103->104->105 = 3 rising candles out of the point of the V.
    closes = [105.0, 104.0, 103.0, 102.0, 103.0, 104.0, 105.0]
    sig = _feed(s, closes)
    assert sig is not None
    assert sig.side == Side.LONG
    assert sig.setup_id == SETUP_ID
    assert sig.rationale  # enriched trade intent carries a human reason


def test_long_v_requires_trend_alignment():
    """Confirmation #3: no long if EMA(9) < EMA(21) (down-aligned)."""
    s = VReversalStrategy(_config())
    closes = [105.0, 104.0, 103.0, 102.0, 103.0, 104.0, 105.0]
    sig = _feed(s, closes, ema9_5m=99.0, ema21_5m=100.0)
    assert sig is None


def test_long_v_requires_enough_impulse_candles():
    """Confirmation #4: only 2 rising candles out of the V → no signal (need 3)."""
    s = VReversalStrategy(_config())
    # 104->103->102 descent, then only 103->104 (2 up) before we stop
    closes = [104.0, 103.0, 102.0, 103.0, 104.0]
    sig = _feed(s, closes)
    assert sig is None


def test_no_signal_without_a_v_flip():
    """A pure uptrend (no descent / no V) does not trigger V-Reversal."""
    s = VReversalStrategy(_config())
    closes = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0]
    sig = _feed(s, closes)
    assert sig is None


# ---------------------------------------------------------------------------
# The short V (inverted): sharp ascent that snaps down
# ---------------------------------------------------------------------------

def test_short_inverted_v_fires():
    s = VReversalStrategy(_config())
    closes = [95.0, 96.0, 97.0, 98.0, 97.0, 96.0, 95.0]
    sig = _feed(s, closes, ema9_5m=99.0, ema21_5m=100.0, l2_imbalance=-0.2)
    assert sig is not None
    assert sig.side == Side.SHORT


# ---------------------------------------------------------------------------
# Mandatory volatility lockout runs first
# ---------------------------------------------------------------------------

def test_volatility_lockout_blocks_signal():
    s = VReversalStrategy(_config())
    closes = [105.0, 104.0, 103.0, 102.0, 103.0, 104.0, 105.0]
    # wide spread → lockout, even on an otherwise valid V
    sig = _feed(s, closes, spread_bps=50.0)
    assert sig is None


# ---------------------------------------------------------------------------
# Management profile flows from config
# ---------------------------------------------------------------------------

def test_signal_carries_management_profile_from_config():
    s = VReversalStrategy(_config())
    closes = [105.0, 104.0, 103.0, 102.0, 103.0, 104.0, 105.0]
    sig = _feed(s, closes)
    assert sig is not None
    assert sig.management_profile is not None
    assert sig.management_profile.stop_style == "ratchet"


# ---------------------------------------------------------------------------
# Bar-close accumulation (snag #47): one close per bar window, never per tick.
#
# Live BTC/ETH mark_px arrives as sub-second WS ticks that sit flat at
# integer-dollar granularity. Accumulating every tick buried the V under flat
# repeats and defeated _detect_v's strict monotonicity (0 live fires). The
# strategy now samples one close per bar window (updated_ts_ms floored to
# v_reversal_bar_interval_ms, default 60s).
# ---------------------------------------------------------------------------

_V_SHAPE = [105.0, 104.0, 103.0, 102.0, 103.0, 104.0, 105.0]


def _tick(px: float, ts_ms: int, **overrides) -> dict:
    """One feature snapshot (a single WS tick) at wall-clock ts_ms."""
    base = dict(adx_1m=30.0, spread_bps=2.0, atr_1m=0.5, ema9_5m=101.0,
                ema21_5m=100.0, l2_imbalance=0.2, symbol="BTC")
    base.update(overrides)
    return make_features(**{**base, "mark_px": px, "oracle_px": px, "updated_ts_ms": ts_ms})


def test_intra_bar_ticks_collapse_to_one_close_per_bar():
    """A V across 7 bars fires even when each bar arrives as many flat ticks."""
    s = VReversalStrategy(_config())
    base = 1_700_000_000_000
    result = None
    for bar_i, px in enumerate(_V_SHAPE):
        minute = base + bar_i * 60_000
        for t in range(8):  # 8 intra-minute ticks at the same price
            result = s.on_bar(_tick(px, minute + t * 1000))
    assert list(s._closes) == _V_SHAPE  # 56 ticks in, exactly 7 bar closes sampled
    assert result is not None
    assert result.side == Side.LONG


def test_all_ticks_in_one_bar_stay_in_warmup():
    """Every update inside a single bar window samples ONE close, so the series
    cannot advance on tick spam alone (the #47 failure mode, asserted directly)."""
    s = VReversalStrategy(_config())
    base = 1_700_000_000_000
    result = None
    for t, px in enumerate(_V_SHAPE * 5):  # 35 ticks, all inside one bar window
        result = s.on_bar(_tick(px, base + t * 1000))
    assert list(s._closes) == [_V_SHAPE[0]]
    assert result is None


def test_bar_interval_is_configurable():
    """The bar window is tunable via config; a 1s interval samples every tick."""
    s = VReversalStrategy(_config(v_reversal_bar_interval_ms=1_000))
    base = 1_700_000_000_000
    result = None
    for i, px in enumerate(_V_SHAPE):
        result = s.on_bar(_tick(px, base + i * 1_000))
    assert result is not None
    assert result.side == Side.LONG


def test_missing_timestamp_does_not_accumulate():
    """No usable updated_ts_ms → no bar boundary → fail-safe skip, never a
    fallback to per-tick pollution."""
    s = VReversalStrategy(_config())
    for px in _V_SHAPE:
        s.on_bar(_tick(px, 0))  # ts_ms falsy → no bucket
    assert len(s._closes) == 0


def test_backward_clock_step_does_not_resample():
    """A backward wall-clock / NTP step (earlier bucket) must not re-sample."""
    s = VReversalStrategy(_config())
    base = 1_700_000_000_000
    s.on_bar(_tick(105.0, base + 2 * 60_000))  # bar bucket N+2 → sampled
    s.on_bar(_tick(104.0, base + 1 * 60_000))  # clock steps back → skip
    s.on_bar(_tick(103.0, base + 0 * 60_000))  # still earlier → skip
    assert list(s._closes) == [105.0]
