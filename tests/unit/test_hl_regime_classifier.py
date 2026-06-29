"""Pure-logic tests for RegimeClassifier (Story 231).

No Redis, no I/O — drives every branch with synthetic feature dicts. Covers the
warmup guard, the three regime branches, the rolling ATR-percentile off-by-one,
and the bounded-confidence invariant.
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from strategy.regime_classifier import (
    REGIME_RANGE,
    REGIME_TRENDING,
    REGIME_VOLATILE,
    RegimeClassifier,
    RegimeDecision,
)

_ORACLE_PX = 50_000.0


def _config(**overrides) -> dict:
    cfg = {
        "adx_trend_min": 25.0,
        "adx_range_max": 20.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "vol_atr_percentile": 80.0,
        "regime_atr_window": 100,
        "regime_atr_min_samples": 20,
    }
    cfg.update(overrides)
    return cfg


def _features(*, adx: float, atr_bps: float, ema: float = 100.0, spread: float = 5.0) -> dict:
    """Build a feature dict for a target ATR in bps: atr_1m = atr_bps * oracle_px / 1e4."""
    return {
        "adx_1m": adx,
        "atr_1m": atr_bps * _ORACLE_PX / 10_000.0,
        "oracle_px": _ORACLE_PX,
        "ema20_15m": ema,
        "spread_bps": spread,
    }


class TestWarmupGuard:
    @pytest.mark.parametrize(
        "features",
        [
            {"atr_1m": 10.0, "oracle_px": _ORACLE_PX},  # missing adx_1m
            {"adx_1m": 30.0, "oracle_px": _ORACLE_PX},  # missing atr_1m
            {"adx_1m": 30.0, "atr_1m": 10.0},  # missing oracle_px
            {"adx_1m": 30.0, "atr_1m": 10.0, "oracle_px": 0.0},  # zero oracle_px
        ],
    )
    def test_warmup_returns_none(self, features):
        assert RegimeClassifier(_config()).classify(features) is None

    def test_warmup_does_not_push_to_atr_window(self):
        classifier = RegimeClassifier(_config())
        classifier.classify({"atr_1m": 10.0, "oracle_px": _ORACLE_PX})
        assert len(classifier._atr_window) == 0


class TestTrending:
    def test_high_adx_flat_ema_is_trending(self):
        # ADX-only contract: a high ADX classifies TRENDING immediately, and a FLAT
        # ema20_15m across consecutive calls must NOT drop it back to RANGE. This is
        # the live steady-state (ADX 75, EMA flat between 15m closes) the old
        # rising-EMA gate mislabelled — pinning the 0.3 confidence-floor symptom.
        classifier = RegimeClassifier(_config())
        first = classifier.classify(_features(adx=75.0, atr_bps=2.0, ema=100.0))
        assert first.regime == REGIME_TRENDING
        second = classifier.classify(_features(adx=75.0, atr_bps=2.0, ema=100.0))
        assert second.regime == REGIME_TRENDING
        assert second.adx == pytest.approx(75.0)

    def test_adx_just_above_threshold_is_trending(self):
        decision = RegimeClassifier(_config()).classify(
            _features(adx=35.0, atr_bps=2.0, ema=100.0)
        )
        assert decision.regime == REGIME_TRENDING


class TestRange:
    def test_low_adx_flat_ema_is_range(self):
        decision = RegimeClassifier(_config()).classify(
            _features(adx=15.0, atr_bps=2.0, ema=100.0)
        )
        assert decision.regime == REGIME_RANGE

    def test_in_between_adx_band_defaults_to_range(self):
        # ADX between adx_range_max (20) and adx_trend_min (25): no confirmed trend,
        # not ranging -> RANGE is the safe default label.
        decision = RegimeClassifier(_config()).classify(
            _features(adx=22.0, atr_bps=2.0, ema=100.0)
        )
        assert decision.regime == REGIME_RANGE


class TestVolatile:
    def test_absolute_atr_lockout_before_window_fills(self):
        # atr 120 bps > vol_lockout_atr_bps (100), single sample -> VOLATILE via the
        # absolute lockout (percentile is still -1.0 during warmup).
        decision = RegimeClassifier(_config()).classify(
            _features(adx=35.0, atr_bps=120.0, ema=100.0)
        )
        assert decision.regime == REGIME_VOLATILE
        assert decision.atr_percentile == pytest.approx(-1.0)

    def test_absolute_spread_lockout(self):
        decision = RegimeClassifier(_config()).classify(
            _features(adx=15.0, atr_bps=2.0, ema=100.0, spread=25.0)
        )
        assert decision.regime == REGIME_VOLATILE

    def test_atr_percentile_spike_off_by_one(self):
        classifier = RegimeClassifier(_config())
        # Descending baseline so each new sample ranks LOW (never trips the percentile
        # path); each below the absolute lockout, low ADX so the baseline is RANGE.
        decisions = [
            classifier.classify(_features(adx=15.0, atr_bps=float(b), ema=100.0))
            for b in range(21, 1, -1)  # 21, 20, ..., 2 -> exactly 20 samples
        ]
        # Before min_samples (20) is reached, the percentile is the -1.0 sentinel.
        assert decisions[9].atr_percentile == pytest.approx(-1.0)
        # The 20th sample fills the window but still ranks low -> stays RANGE.
        assert decisions[-1].regime == REGIME_RANGE
        assert 0.0 <= decisions[-1].atr_percentile <= 100.0
        # A spike that out-ranks the filled window (but stays UNDER the absolute
        # lockout) trips VOLATILE purely via the percentile path.
        spike = classifier.classify(_features(adx=15.0, atr_bps=50.0, ema=100.0))
        assert spike.regime == REGIME_VOLATILE
        assert 0.0 <= spike.atr_percentile <= 100.0


class TestConfidenceBounded:
    @pytest.mark.parametrize(
        "features",
        [
            _features(adx=35.0, atr_bps=2.0, ema=100.0),  # trend-ish
            _features(adx=15.0, atr_bps=2.0, ema=100.0),  # range
            _features(adx=22.0, atr_bps=2.0, ema=100.0),  # in-between band
            _features(adx=35.0, atr_bps=120.0, ema=100.0),  # volatile (lockout)
            _features(adx=0.0, atr_bps=2.0, ema=100.0),  # dead-flat
        ],
    )
    def test_confidence_within_unit_interval(self, features):
        decision = RegimeClassifier(_config()).classify(features)
        assert isinstance(decision, RegimeDecision)
        assert 0.0 <= decision.confidence <= 1.0


class TestRelativeSpikeGate:
    """The relative atr_percentile VOLATILE trigger must also clear a spike floor.

    Pure rank conflates a trend's natural ATR expansion (current bar in the top
    of its own recent history) with toxic chop. Calibrated on the live BTC/ETH
    distribution: in a clean ADX-65+ trend the smoothed ATR ranges only to ~2x
    its window median, so a 1.8x multiplier keeps clean-trend wiggle TRENDING
    while a genuine spike still trips VOLATILE. The absolute lockout is untouched.
    """

    def _fill_flat(self, classifier, *, atr_bps: float, adx: float = 75.0, n: int = 100):
        for _ in range(n):
            classifier.classify(_features(adx=adx, atr_bps=atr_bps, ema=100.0))

    def test_fix_high_rank_modest_atr_stays_trending(self):
        # Flat baseline -> the next bar ranks at the very TOP of its own window
        # (old percentile-only rule would call this VOLATILE), but at 1.5x the
        # window median it is below the 1.8x spike floor -> stays TRENDING.
        clf = RegimeClassifier(_config(vol_rel_spike_mult=1.8))
        self._fill_flat(clf, atr_bps=1.0)
        d = clf.classify(_features(adx=75.0, atr_bps=1.5, ema=100.0))
        assert d.atr_percentile >= 80.0  # rank trigger IS met (old rule -> VOLATILE)
        assert d.regime == REGIME_TRENDING  # spike gate keeps it TRENDING

    def test_fix_genuine_spike_still_volatile(self):
        clf = RegimeClassifier(_config(vol_rel_spike_mult=1.8))
        self._fill_flat(clf, atr_bps=1.0)
        d = clf.classify(_features(adx=75.0, atr_bps=3.0, ema=100.0))  # 3x median
        assert d.regime == REGIME_VOLATILE

    def test_fix_absolute_lockout_unaffected_by_spike_gate(self):
        # atr 120 bps > absolute lockout (100): VOLATILE regardless of the gate,
        # even with a multiplier high enough that the relative path never fires.
        d = RegimeClassifier(_config(vol_rel_spike_mult=99.0)).classify(
            _features(adx=75.0, atr_bps=120.0, ema=100.0)
        )
        assert d.regime == REGIME_VOLATILE

    @pytest.mark.parametrize(
        "atr_bps,expected",
        [(1.7, REGIME_TRENDING), (1.8, REGIME_VOLATILE)],
    )
    def test_fix_spike_multiplier_boundary(self, atr_bps, expected):
        # Window median == 1.0, multiplier 1.8 -> threshold 1.8. Just under stays
        # TRENDING; at/above trips VOLATILE.
        clf = RegimeClassifier(_config(vol_rel_spike_mult=1.8))
        self._fill_flat(clf, atr_bps=1.0)
        d = clf.classify(_features(adx=75.0, atr_bps=atr_bps, ema=100.0))
        assert d.regime == expected


class TestHtfAdxKey:
    """HL-PR-06 fix: the regime gate reads a higher-timeframe ADX (``regime_adx_key``).

    Regime is an HTF structural concept; a 14-period ADX on 1m bars runs hot inside an HTF
    range and pinned the classifier TRENDING (the zero-trades deadlock). With
    ``regime_adx_key="adx_15m"`` the label tracks the HTF state and ignores the 1m ADX.
    """

    def _cfg(self) -> dict:
        return _config(regime_adx_key="adx_15m")

    def _feat(self, *, adx_15m, adx_1m: float, atr_bps: float = 2.0) -> dict:
        f = _features(adx=adx_1m, atr_bps=atr_bps, ema=100.0)
        f["adx_15m"] = adx_15m
        return f

    def test_htf_range_with_hot_1m_adx_is_range(self):
        # The exact deadlock: 1m ADX screaming (90) inside an HTF range (15m ADX 12).
        decision = RegimeClassifier(self._cfg()).classify(self._feat(adx_15m=12.0, adx_1m=90.0))
        assert decision.regime == REGIME_RANGE
        assert decision.adx == pytest.approx(12.0)  # reports the HTF adx, not the 1m

    def test_htf_trend_is_trending(self):
        decision = RegimeClassifier(self._cfg()).classify(self._feat(adx_15m=40.0, adx_1m=5.0))
        assert decision.regime == REGIME_TRENDING

    def test_dead_zone_resolves_to_range_on_htf(self):
        # 20-25 band on the HTF adx → RANGE (explicit, documented), driven by 15m not 1m.
        decision = RegimeClassifier(self._cfg()).classify(self._feat(adx_15m=22.0, adx_1m=99.0))
        assert decision.regime == REGIME_RANGE

    def test_htf_adx_warmup_returns_none(self):
        # adx_15m absent (HTF warmup) → no classification published, even with adx_1m present.
        decision = RegimeClassifier(self._cfg()).classify(
            {"adx_1m": 90.0, "atr_1m": 2.0 * _ORACLE_PX / 10_000.0, "oracle_px": _ORACLE_PX}
        )
        assert decision is None


class TestRegimeFilterHtfKey:
    def test_is_trend_is_range_read_configured_key(self):
        from strategy.regimes import RegimeFilter
        rf = RegimeFilter(_config(regime_adx_key="adx_15m"))
        feats = {"adx_1m": 90.0, "adx_15m": 10.0}
        assert rf.is_trend(feats) is False   # ignores the hot 1m adx
        assert rf.is_range(feats) is True    # 15m adx 10 < 20 → range

    def test_default_key_is_adx_1m_backward_compatible(self):
        from strategy.regimes import RegimeFilter
        rf = RegimeFilter(_config())  # no regime_adx_key
        assert rf.is_trend({"adx_1m": 30.0}) is True
        assert rf.is_range({"adx_1m": 10.0}) is True


def test_track_boundary_no_contracts_import():
    """HARD HL rule: the pure classifier must not import Polymarket `contracts`."""
    path = Path(__file__).resolve().parents[2] / "src" / "strategy" / "regime_classifier.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("contracts")
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "contracts"
