"""Integration tests — VP-confluence wiring across the three APA plugins.

Each APA plugin emits a structural invalidation level and now gates it against a
volume node (v_reversal → LVN "void"; abrupte_ontsnapping / onderbreking → HVN
shelf). These tests pin the four behaviours that matter for every plugin:

  A. flag OFF (default) → byte-identical: a scenario that fires today still fires.
  B. flag ON + node at the level → fires (confluence confirmed).
  C. flag ON + node present but far → vetoed (the tightening filter bites).
  D. flag ON + node absent (None) → fires (fail-open; Snag #65 LVN sparsity).

The wiring must only ever REMOVE signals (a confirmation filter), never add one,
and never veto when the node is unavailable — so the default-off path stays
identical to today and the (dormant, net-negative) plugins are not silently
disabled by a missing node.
"""

from __future__ import annotations

from domain.types import Side
from strategy.plugins.abrupte_ontsnapping import SETUP_ID as AO_SETUP_ID
from strategy.plugins.abrupte_ontsnapping import AbrupteOntsnappingStrategy
from strategy.plugins.onderbreking import SETUP_ID as OB_SETUP_ID
from strategy.plugins.onderbreking import OnderbrekingStrategy
from strategy.plugins.v_reversal import SETUP_ID as VR_SETUP_ID
from strategy.plugins.v_reversal import VReversalStrategy
from tests.unit.test_hl_strategies import make_features

_BASE_TS = 1_700_000_000_000


# ===========================================================================
# v_reversal — LVN "void" arm
# ===========================================================================

_VR_LONG_CLOSES = [105.0, 104.0, 103.0, 102.0, 103.0, 104.0, 105.0]  # trough = 102.0
_VR_TROUGH = 102.0
_VR_SHORT_CLOSES = [95.0, 96.0, 97.0, 98.0, 97.0, 96.0, 95.0]  # peak = 98.0
_VR_PEAK = 98.0


def _vr_config(**overrides) -> dict:
    base = {
        "v_reversal_impulse_candles": 3,
        "v_reversal_descent_candles": 3,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "management_profiles": {VR_SETUP_ID: {"stop_style": "ratchet", "tp_split": "40_40_20"}},
    }
    base.update(overrides)
    return base


def _vr_feed(strategy, closes, **feature_overrides):
    defaults = dict(
        adx_1m=30.0, spread_bps=2.0, atr_1m=0.5, ema9_5m=101.0, ema21_5m=100.0,
        l2_imbalance=0.2, symbol="BTC",
    )
    defaults.update(feature_overrides)
    result = None
    for i, px in enumerate(closes):
        feats = make_features(**{
            **defaults, "mark_px": px, "oracle_px": px,
            "updated_ts_ms": _BASE_TS + i * 60_000,
        })
        result = strategy.on_bar(feats)
    return result


class TestVReversalConfluence:
    def test_flag_off_fires_byte_identical(self):
        sig = _vr_feed(VReversalStrategy(_vr_config()), _VR_LONG_CLOSES)
        assert sig is not None
        assert sig.side == Side.LONG

    def test_flag_on_void_at_trough_fires(self):
        s = VReversalStrategy(_vr_config(v_reversal_vp_confluence=True))
        sig = _vr_feed(s, _VR_LONG_CLOSES, vp_lvn_below=_VR_TROUGH)
        assert sig is not None
        assert sig.side == Side.LONG

    def test_flag_on_far_void_vetoes(self):
        s = VReversalStrategy(_vr_config(v_reversal_vp_confluence=True))
        sig = _vr_feed(s, _VR_LONG_CLOSES, vp_lvn_below=90.0)  # void nowhere near the trough
        assert sig is None

    def test_flag_on_absent_void_fail_open_fires(self):
        # vp_lvn_below never set → node None → must NOT veto (Snag #65 sparsity).
        s = VReversalStrategy(_vr_config(v_reversal_vp_confluence=True))
        sig = _vr_feed(s, _VR_LONG_CLOSES)
        assert sig is not None
        assert sig.side == Side.LONG

    def test_flag_on_short_reads_above_node(self):
        # SHORT confluence must read vp_lvn_above (resistance-side void), not below.
        s = VReversalStrategy(_vr_config(v_reversal_vp_confluence=True))
        sig = _vr_feed(
            s, _VR_SHORT_CLOSES,
            ema9_5m=99.0, ema21_5m=100.0, l2_imbalance=-0.2, vp_lvn_above=_VR_PEAK,
        )
        assert sig is not None
        assert sig.side == Side.SHORT

    def test_flag_on_short_far_above_node_vetoes(self):
        s = VReversalStrategy(_vr_config(v_reversal_vp_confluence=True))
        sig = _vr_feed(
            s, _VR_SHORT_CLOSES,
            ema9_5m=99.0, ema21_5m=100.0, l2_imbalance=-0.2, vp_lvn_above=110.0,
        )
        assert sig is None


# ===========================================================================
# abrupte_ontsnapping — HVN shelf arm (broken level flips to S/R)
# ===========================================================================


def _ao_config(**overrides) -> dict:
    base = {
        "rel_volume_min": 1.8,
        "lookback_bars": 5,
        "retest_band_bps": 15.0,
        "level_buffer_bps": 10.0,
        "imbalance_min": 0.05,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "management_profiles": {AO_SETUP_ID: {"stop_style": "ratchet", "tp_split": "40_40_20"}},
    }
    base.update(overrides)
    return base


def _ao_features(*, mark_px=100.0, range_high=101.0, range_low=99.0, range_pct=0.5,
                 rel_volume_1m=1.0, l2_imbalance=0.2, spread_bps=2.0, atr_1m=None,
                 updated_ts_ms=_BASE_TS, **extra) -> dict:
    feats = {
        "mark_px": mark_px, "oracle_px": mark_px, "range_high": range_high,
        "range_low": range_low, "range_pct": range_pct, "rel_volume_1m": rel_volume_1m,
        "l2_imbalance": l2_imbalance, "spread_bps": spread_bps, "atr_1m": atr_1m,
        "symbol": "BTC", "updated_ts_ms": updated_ts_ms,
    }
    feats.update(extra)  # vp_* injection
    return feats


def _ao_upbreak_retest(s, *, vp=None, retest_mark_px=101.05, lookback_bars=5):
    """High-vol up-break above range_high=101.0, then retest near the broken level.

    ``vp`` (when not None) sets vp_hvn_below on the retest bar — broken_level = 101.0.
    """
    s.on_bar(_ao_features(mark_px=101.5, range_pct=1.5, rel_volume_1m=3.0, l2_imbalance=0.0))
    for i in range(lookback_bars - 2):
        s.on_bar(_ao_features(range_pct=0.5, rel_volume_1m=1.0, updated_ts_ms=_BASE_TS + (i + 1) * 1000))
    extra = {"vp_hvn_below": vp} if vp is not None else {}
    retest = _ao_features(
        mark_px=retest_mark_px, range_pct=0.5, rel_volume_1m=1.0, l2_imbalance=0.3,
        updated_ts_ms=_BASE_TS + lookback_bars * 1000, **extra,
    )
    return s.on_bar(retest)


class TestAbrupteOntsnappingConfluence:
    def test_flag_off_fires_byte_identical(self):
        sig = _ao_upbreak_retest(AbrupteOntsnappingStrategy(_ao_config()))
        assert sig is not None
        assert sig.side == Side.LONG

    def test_flag_on_shelf_at_level_fires(self):
        s = AbrupteOntsnappingStrategy(_ao_config(abrupte_vp_confluence=True))
        sig = _ao_upbreak_retest(s, vp=101.0)  # HVN shelf at the broken level
        assert sig is not None
        assert sig.side == Side.LONG

    def test_flag_on_far_shelf_vetoes(self):
        s = AbrupteOntsnappingStrategy(_ao_config(abrupte_vp_confluence=True))
        sig = _ao_upbreak_retest(s, vp=95.0)  # shelf nowhere near the broken level
        assert sig is None

    def test_flag_on_absent_shelf_fail_open_fires(self):
        s = AbrupteOntsnappingStrategy(_ao_config(abrupte_vp_confluence=True))
        sig = _ao_upbreak_retest(s)  # vp_hvn_below absent → fail-open
        assert sig is not None
        assert sig.side == Side.LONG


# ===========================================================================
# onderbreking — HVN shelf arm (interruption extreme bounces off a shelf)
# ===========================================================================


def _ob_config(**overrides) -> dict:
    base = {
        "onderbreking_impulse_candles": 3,
        "onderbreking_interrupt_candles": 2,
        "imbalance_min": 0.05,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "management_profiles": {OB_SETUP_ID: {"stop_style": "ratchet", "tp_split": "30_30_40"}},
    }
    base.update(overrides)
    return base


def _ob_features(*, mark_px=100.0, ema9_5m=105.0, ema21_5m=100.0, adx_1m=30.0,
                 l2_imbalance=0.2, spread_bps=2.0, atr_1m=None, updated_ts_ms=_BASE_TS,
                 **extra) -> dict:
    feats = {
        "mark_px": mark_px, "oracle_px": mark_px, "ema9_5m": ema9_5m, "ema21_5m": ema21_5m,
        "adx_1m": adx_1m, "l2_imbalance": l2_imbalance, "spread_bps": spread_bps,
        "atr_1m": atr_1m, "symbol": "BTC", "updated_ts_ms": updated_ts_ms,
    }
    feats.update(extra)  # vp_* injection
    return feats


def _ob_uptrend(s, *, vp=None, impulse_candles=3, interrupt_candles=2):
    """Up-impulse → 2-bar stutter → resumption. interrupt_extreme = 103.0.

    ``vp`` (when not None) sets vp_hvn_below on the resumption (emitting) bar.
    """
    price = 100.0
    n = impulse_candles + 1
    for i in range(n):
        price += 1.0
        s.on_bar(_ob_features(mark_px=price, updated_ts_ms=_BASE_TS + i * 1000))
    for j in range(interrupt_candles):
        price -= 0.5
        s.on_bar(_ob_features(mark_px=price, updated_ts_ms=_BASE_TS + (n + j) * 1000))
    interrupt_low = price
    price += 1.5
    extra = {"vp_hvn_below": vp} if vp is not None else {}
    sig = s.on_bar(_ob_features(
        mark_px=price, updated_ts_ms=_BASE_TS + (n + interrupt_candles) * 1000, **extra,
    ))
    return sig, interrupt_low


class TestOnderbrekingConfluence:
    def test_flag_off_fires_byte_identical(self):
        sig, _ = _ob_uptrend(OnderbrekingStrategy(_ob_config()))
        assert sig is not None
        assert sig.side == Side.LONG

    def test_flag_on_shelf_at_extreme_fires(self):
        s = OnderbrekingStrategy(_ob_config(onderbreking_vp_confluence=True))
        sig, interrupt_low = _ob_uptrend(s, vp=103.0)  # HVN shelf at the interruption low
        assert sig is not None
        assert sig.side == Side.LONG

    def test_flag_on_far_shelf_vetoes(self):
        s = OnderbrekingStrategy(_ob_config(onderbreking_vp_confluence=True))
        sig, _ = _ob_uptrend(s, vp=95.0)  # shelf nowhere near the interruption extreme
        assert sig is None

    def test_flag_on_absent_shelf_fail_open_fires(self):
        s = OnderbrekingStrategy(_ob_config(onderbreking_vp_confluence=True))
        sig, _ = _ob_uptrend(s)  # vp_hvn_below absent → fail-open
        assert sig is not None
        assert sig.side == Side.LONG
