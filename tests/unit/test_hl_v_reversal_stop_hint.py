"""Phase 1 (HL structural-R) — v_reversal emits its V-trough stop_px hint.

The V trough (``closes[trough_idx]``) is the exact structural invalidation of the
snap-back. Mirroring onderbreking/abrupte_ontsnapping, the strategy now applies a
bps buffer in the loss direction and sets ``stop_px`` on the returned Signal. The
risk agent's ``apply_stop_hint`` already validates side + the ``min_atr_pct`` floor
(a trough too close to entry is rejected and the ATR plan stands).
"""

from __future__ import annotations

import pytest

from domain.types import Side
from exits.stop_engine import StopPlan
from exits.trade_intent_hints import BASIS_STRATEGY_HINT, apply_stop_hint
from strategy.plugins.v_reversal import SETUP_ID, VReversalStrategy

from tests.unit.test_hl_strategies import make_features


def _config(**overrides) -> dict:
    base = {
        "v_reversal_impulse_candles": 3,
        "v_reversal_descent_candles": 3,
        "confidence": 0.62,
        "default_size": 1.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
    }
    base.update(overrides)
    return base


def _feed(strategy: VReversalStrategy, closes: list[float], **feature_overrides):
    result = None
    defaults = dict(
        adx_1m=30.0, spread_bps=2.0, atr_1m=0.5,
        ema9_5m=101.0, ema21_5m=100.0, l2_imbalance=0.2, symbol="BTC",
    )
    defaults.update(feature_overrides)
    for i, px in enumerate(closes):
        feats = make_features(**{**defaults, "mark_px": px, "oracle_px": px,
                                 "updated_ts_ms": 1_700_000_000_000 + i * 60_000})
        result = strategy.on_bar(feats)
    return result


# The long V: descent 105->104->103->102 then snap 103->104->105.
# trough = closes[len-impulse-1] = closes[3] = 102.0.
_LONG_V = [105.0, 104.0, 103.0, 102.0, 103.0, 104.0, 105.0]
# The short inverted-V: ascent 95->96->97->98 then snap 97->96->95. peak=98.0.
_SHORT_V = [95.0, 96.0, 97.0, 98.0, 97.0, 96.0, 95.0]


class TestVReversalEmitsStopHint:
    def test_long_v_sets_stop_below_trough(self):
        s = VReversalStrategy(_config())
        sig = _feed(s, _LONG_V)
        assert sig is not None
        assert sig.side == Side.LONG
        assert sig.stop_px is not None
        # default buffer 5 bps below the trough close (102.0)
        assert sig.stop_px == pytest.approx(102.0 * (1 - 5.0 / 10_000.0))
        assert sig.stop_px < 102.0  # below the trough (loss direction for a LONG)

    def test_short_v_sets_stop_above_peak(self):
        s = VReversalStrategy(_config())
        sig = _feed(s, _SHORT_V, ema9_5m=99.0, ema21_5m=100.0, l2_imbalance=-0.2)
        assert sig is not None
        assert sig.side == Side.SHORT
        assert sig.stop_px is not None
        assert sig.stop_px == pytest.approx(98.0 * (1 + 5.0 / 10_000.0))
        assert sig.stop_px > 98.0  # above the peak (loss direction for a SHORT)

    def test_buffer_is_configurable(self):
        s = VReversalStrategy(_config(v_reversal_stop_buffer_bps=20.0))
        sig = _feed(s, _LONG_V)
        assert sig is not None
        assert sig.stop_px == pytest.approx(102.0 * (1 - 20.0 / 10_000.0))

    def test_stop_px_in_metadata(self):
        s = VReversalStrategy(_config())
        sig = _feed(s, _LONG_V)
        assert sig is not None
        assert sig.metadata.get("stop_px") == pytest.approx(sig.stop_px)


class TestVReversalHintHonoredByRiskAgent:
    def test_long_v_trough_replaces_atr_plan(self):
        s = VReversalStrategy(_config())
        sig = _feed(s, _LONG_V)
        assert sig is not None and sig.stop_px is not None
        entry = 105.0  # latest close = reference entry
        atr_plan = StopPlan(
            stop_px=entry - 2.5, stop_distance=2.5, k_used=2.5,
            basis="atr", regime="TRENDING", reduce_size_signal=False,
        )
        out = apply_stop_hint(atr_plan, sig.stop_px, entry, "LONG", {"min_atr_pct": 0.0010})
        # trough stop (101.949) is ~3 below entry, well beyond the 10 bps floor.
        assert out.basis == BASIS_STRATEGY_HINT
        assert out.stop_px == pytest.approx(sig.stop_px)

    def test_trough_closer_than_min_atr_pct_rejected(self):
        # When the trough sits inside the min_atr_pct floor (entry barely above the
        # trough), apply_stop_hint must reject the hint and keep the ATR plan.
        entry = 102.05  # only ~0.1 above a 101.949 trough stop -> < 0.10% floor at high min
        s = VReversalStrategy(_config())
        sig = _feed(s, _LONG_V)
        assert sig is not None and sig.stop_px is not None
        atr_plan = StopPlan(
            stop_px=entry - 5.0, stop_distance=5.0, k_used=2.5,
            basis="atr", regime="TRENDING", reduce_size_signal=False,
        )
        # Force a high floor so the ~0.1-wide trough hint is below it.
        out = apply_stop_hint(atr_plan, sig.stop_px, entry, "LONG", {"min_atr_pct": 0.01})
        assert out is atr_plan
        assert out.basis == "atr"
