"""Dynamic signal-confidence model + its effect on trend/V-Reversal (REC 3).

The 2026-06-15 HL trade analysis (§6 root-cause #2): every strategy returned a
fixed confidence (trend=0.65, v_reversal=0.62), so the TA agent's confidence gate
(min_confidence_threshold=0.58) was theater and trend_continuation always out-ranked
V-Reversal on the arbitration tiebreak. Un-stubbing confidence:
  - drops a marginal trend BELOW the gate (chop suppressed), and
  - lets a confirmed V-Reversal out-rank a marginal trend (M1 promoted).
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from domain.types import Side
from strategy.confidence import blend_confidence, excess_strength
from strategy.plugins.v_reversal import VReversalStrategy
from strategy.trend import TrendContinuationStrategy
from tests.unit.test_hl_strategies import make_features

# config.risk.min_confidence_threshold (SPEC-000 default) — the TA agent's gate.
MIN_GATE = 0.58


class TestExcessStrength:
    @pytest.mark.parametrize(
        ("value", "threshold", "span", "expected"),
        [
            (25.0, 25.0, 25.0, 0.0),    # at threshold -> 0
            (37.5, 25.0, 25.0, 0.5),    # half a span beyond -> 0.5
            (50.0, 25.0, 25.0, 1.0),    # a full span beyond -> 1.0
            (75.0, 25.0, 25.0, 1.0),    # saturates at 1.0
            (10.0, 25.0, 25.0, 0.0),    # below threshold -> 0
            (50.0, 25.0, 0.0, 0.0),     # degenerate span -> 0
        ],
    )
    def test_excess_strength(self, value, threshold, span, expected):
        assert excess_strength(value, threshold, span=span) == pytest.approx(expected)


class TestBlendConfidence:
    def test_empty_components_returns_floor(self):
        assert blend_confidence([], floor=0.5, ceiling=0.9) == pytest.approx(0.5)

    def test_all_zero_returns_floor(self):
        assert blend_confidence([0.0, 0.0], floor=0.5, ceiling=0.9) == pytest.approx(0.5)

    def test_all_one_returns_ceiling(self):
        assert blend_confidence([1.0, 1.0], floor=0.5, ceiling=0.9) == pytest.approx(0.9)

    def test_mean_positions_in_band(self):
        # mean strength 0.5 -> midpoint of [0.5, 0.9] = 0.7
        assert blend_confidence([0.0, 1.0], floor=0.5, ceiling=0.9) == pytest.approx(0.7)

    def test_components_clamped_before_blend(self):
        assert blend_confidence([2.0, -1.0], floor=0.5, ceiling=0.9) == pytest.approx(0.7)

    def test_inverted_band_clamped_to_floor(self):
        # ceiling < floor must not invert the ranking; clamps to floor.
        assert blend_confidence([1.0], floor=0.7, ceiling=0.5) == pytest.approx(0.7)


class TestTrendConfidence:
    def _strat(self, **cfg):
        return TrendContinuationStrategy(cfg)

    def test_marginal_trend_below_gate(self):
        # ADX just above its 25 gate, imbalance just above 0.10 -> near floor < 0.58.
        conf = self._strat()._signal_confidence(26.0, 0.11)
        assert conf < MIN_GATE

    def test_floor_at_exact_thresholds(self):
        assert self._strat()._signal_confidence(25.0, 0.10) == pytest.approx(0.50)

    def test_strong_trend_high(self):
        # ADX a full span beyond (50), imbalance 4x its gate (0.50) -> ceiling 0.92.
        conf = self._strat()._signal_confidence(50.0, 0.50)
        assert conf == pytest.approx(0.92)
        assert conf > MIN_GATE

    def test_dynamic_off_returns_fixed_stub(self):
        conf = self._strat(confidence_dynamic=False)._signal_confidence(50.0, 0.50)
        assert conf == pytest.approx(0.65)

    def test_on_bar_confidence_is_dynamic(self):
        # Strong LONG features -> the published signal carries the dynamic confidence.
        s = self._strat()
        result = s.on_bar(make_features(
            adx_1m=50.0, ema9_5m=200.0, ema21_5m=190.0,
            l2_imbalance=0.5, spread_bps=5.0, atr_1m=10.0,
            oracle_px=30_000.0, mark_px=30_000.0,
        ))
        assert result is not None and result.side == Side.LONG
        assert result.confidence == pytest.approx(0.92)
        assert result.confidence > MIN_GATE


class TestVReversalConfidence:
    def _strat(self, **cfg):
        return VReversalStrategy(cfg)

    # Long V: closes step strictly up out of the trough (impulse run).
    _MIN_V = [100.0, 101.0, 102.0, 103.0]           # run length 3 == impulse_candles
    _STRONG_V = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0]  # run length 6

    def test_minimal_v_at_floor_and_clears_gate(self):
        conf = self._strat()._signal_confidence(self._MIN_V, Side.LONG, 0.05)
        assert conf == pytest.approx(0.66)
        assert conf >= MIN_GATE

    def test_strong_v_high(self):
        conf = self._strat()._signal_confidence(self._STRONG_V, Side.LONG, 0.25)
        assert conf == pytest.approx(0.98)

    def test_dynamic_off_returns_fixed_stub(self):
        conf = self._strat(confidence_dynamic=False)._signal_confidence(
            self._STRONG_V, Side.LONG, 0.25
        )
        assert conf == pytest.approx(0.62)


class TestM1Promotion:
    """The whole point of REC 3: a confirmed V-Reversal out-ranks a marginal trend."""

    def test_confirmed_v_outranks_marginal_trend(self):
        trend_conf = TrendContinuationStrategy({})._signal_confidence(26.0, 0.11)
        v_conf = VReversalStrategy({})._signal_confidence(
            [100.0, 101.0, 102.0, 103.0], Side.LONG, 0.05
        )
        # Arbitration ranks by confidence desc -> V wins the contested bar.
        assert v_conf > trend_conf

    def test_marginal_trend_suppressed_by_gate(self):
        trend_conf = TrendContinuationStrategy({})._signal_confidence(26.0, 0.11)
        assert trend_conf < MIN_GATE
