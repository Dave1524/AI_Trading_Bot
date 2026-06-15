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
    for i, px in enumerate(closes):
        feats = make_features(**{**defaults, "mark_px": px, "oracle_px": px,
                                 "updated_ts_ms": 1_700_000_000_000 + i * 1000})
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
