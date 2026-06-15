"""Trend continuation strategy for Hyperliquid.

Entry conditions:
  - RegimeFilter: no volatility lockout, is_trend regime
  - 5m EMA(9) vs EMA(21) crossover determines direction: EMA(9) > EMA(21) → LONG, EMA(9) < EMA(21) → SHORT
  - l2_imbalance confirms direction (positive for LONG, negative for SHORT)
"""

from __future__ import annotations

from domain.types import Side
from strategy.base import BaseStrategy, ConditionStatus, Signal
from strategy.confidence import blend_confidence, excess_strength
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_TRENDING
from strategy.regimes import RegimeFilter
from strategy.registry import register

SETUP_ID = "hl_trend_continuation"

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="Trend Continuation",
    family="trend",
    valid_regimes=(REGIME_TRENDING,),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
)


@register(_META)
class TrendContinuationStrategy(BaseStrategy):
    """Trend continuation: 5m EMA crossover + L2 imbalance gate.

    Config keys (with defaults):
      imbalance_min: 0.10    — |l2_imbalance| must exceed this for direction confirmation
      confidence: 0.65       — fixed signal confidence
      default_size: 1.0      — placeholder size; position sizing in HL-PR-09
      adx_trend_min: 25.0    — passed through to RegimeFilter
      spread_bps_lockout: 20.0
      vol_lockout_atr_bps: 100.0
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._regime = RegimeFilter(config)
        self._imbalance_min: float = float(config.get("imbalance_min", 0.10))
        self._confidence: float = float(config.get("confidence", 0.65))
        self._default_size: float = float(config.get("default_size", 1.0))
        # REC 3 (2026-06-15): dynamic confidence from signal strength (un-stub).
        # A marginal trend (ADX/imbalance barely above their gates) lands near the
        # floor — below min_confidence_threshold (0.58) so the TA gate suppresses
        # chop; a strong trend approaches the ceiling. confidence_dynamic=False
        # restores the fixed stub for A/B.
        self._confidence_dynamic: bool = bool(config.get("confidence_dynamic", True))
        self._adx_trend_min: float = float(config.get("adx_trend_min", 25.0))
        self._confidence_floor: float = float(config.get("confidence_floor", 0.50))
        self._confidence_ceiling: float = float(config.get("confidence_ceiling", 0.92))

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate features and return a LONG or SHORT signal, or None.

        Order of checks (mandatory):
          1. volatility_lockout — always first; returns None if True
          2. is_trend regime — returns None if False
          3. 5m EMA(9) vs EMA(21) — determines direction; equal EMAs → None
          4. l2_imbalance confirms direction (positive for LONG, negative for SHORT)
        """
        # 1. Mandatory volatility lockout — never skip
        if self._regime.volatility_lockout(features):
            return None

        # 2. Trend regime gate
        if not self._regime.is_trend(features):
            return None

        # 3. 5m EMA crossover determines direction
        ema9_5m = features.get("ema9_5m")
        ema21_5m = features.get("ema21_5m")
        if ema9_5m is None or ema21_5m is None:
            return None
        if ema9_5m > ema21_5m:
            candidate_side = Side.LONG
        elif ema9_5m < ema21_5m:
            candidate_side = Side.SHORT
        else:
            return None  # equal — no directional conviction

        # 4. L2 order book imbalance confirms direction
        imbalance = features.get("l2_imbalance")
        if imbalance is None:
            return None
        if candidate_side == Side.LONG and imbalance <= self._imbalance_min:
            return None
        if candidate_side == Side.SHORT and imbalance >= -self._imbalance_min:
            return None

        # M2.3 — per-condition diagnostics, built from local vars (no extra reads).
        # Reaching here means every leaf passed, so met=True for all. target is the
        # live instance attribute (reflects config), signed for the tested side.
        adx_1m = features.get("adx_1m")
        imbalance_target = (
            self._imbalance_min if candidate_side == Side.LONG else -self._imbalance_min
        )
        entry_conditions = [
            ConditionStatus(
                name="is_trend",
                computed=adx_1m,
                target=self._regime._adx_trend_min,
                met=True,
            ),
            ConditionStatus(
                name="l2_imbalance",
                computed=imbalance,
                target=imbalance_target,
                met=True,
            ),
        ]

        direction = "bullish" if candidate_side == Side.LONG else "bearish"
        return Signal(
            symbol=features.get("symbol", ""),
            side=candidate_side,
            size=self._default_size,
            confidence=self._signal_confidence(adx_1m, imbalance),
            setup_id=SETUP_ID,
            management_profile=self.management_profile_for(SETUP_ID),
            rationale=f"EMA9/21 {direction} cross, L2 imbalance {imbalance:.2f}",
            metadata={
                "ema9_5m": ema9_5m,
                "ema21_5m": ema21_5m,
                "l2_imbalance": imbalance,
                "adx_1m": adx_1m,
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
            entry_conditions=entry_conditions,
        )

    def _signal_confidence(self, adx_1m: float | None, imbalance: float) -> float:
        """Confidence from trend strength: how far ADX and |imbalance| clear their
        gates. Fixed stub when confidence_dynamic is off."""
        if not self._confidence_dynamic:
            return self._confidence
        return blend_confidence(
            [
                excess_strength(adx_1m or 0.0, self._adx_trend_min, span=self._adx_trend_min),
                excess_strength(abs(imbalance), self._imbalance_min, span=self._imbalance_min * 4.0),
            ],
            floor=self._confidence_floor,
            ceiling=self._confidence_ceiling,
        )
