"""Breakout / volatility expansion strategy for Hyperliquid.

Entry conditions:
  - RegimeFilter: no volatility lockout
  - ATR compression: current atr_5m / rolling_mean(atr_5m, window) < compression_ratio
  - Spread is stable: spread_bps < spread_cap_bps
  - Direction gate: l2_imbalance confirms direction

The strategy maintains an internal rolling window of atr_5m values to detect
compression. Returns None until the window is full (warmup guard).
"""

from __future__ import annotations

from collections import deque

from domain.types import Side
from strategy.base import BaseStrategy, ConditionStatus, Signal
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_VOLATILE
from strategy.regimes import RegimeFilter
from strategy.registry import register

SETUP_ID = "hl_breakout"

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="Breakout (ATR compression + range break)",
    family="breakout",
    # Breakout / volatility expansion works best in volatile regimes where price
    # coils then expands; also eligible when the regime is unknown (None filtering
    # is the caller's responsibility).
    valid_regimes=(REGIME_VOLATILE,),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
)


@register(_META)
class BreakoutStrategy(BaseStrategy):
    """Breakout / volatility expansion: ATR compression + range break.

    Config keys (with defaults):
      compression_ratio: 0.90    — current atr_5m / rolling_mean < this
      atr_window: 20             — rolling ATR window size (5m bars)
      spread_cap_bps: 15.0       — spread must be below this
      imbalance_threshold: 0.05  — |l2_imbalance| threshold for direction gate
      confidence: 0.62           — fixed signal confidence
      default_size: 1.0          — placeholder size; position sizing in HL-PR-09
      spread_bps_lockout: 20.0   — passed through to RegimeFilter
      vol_lockout_atr_bps: 100.0 — passed through to RegimeFilter
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._regime = RegimeFilter(config)
        self._compression_ratio: float = float(config.get("compression_ratio", 0.90))
        self._atr_window: int = int(config.get("atr_window", 20))
        self._spread_cap_bps: float = float(config.get("spread_cap_bps", 15.0))
        self._imbalance_threshold: float = float(config.get("imbalance_threshold", 0.05))
        self._confidence: float = float(config.get("confidence", 0.62))
        self._default_size: float = float(config.get("default_size", 1.0))
        # Rolling ATR history for compression detection
        self._atr_history: deque[float] = deque(maxlen=self._atr_window)

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate features and return a LONG or SHORT breakout signal, or None.

        Order of checks (mandatory):
          1. volatility_lockout — always first; returns None if True
          2. Accumulate atr_5m into rolling window; return None during warmup
          3. ATR compression check — current / mean < compression_ratio
          4. Spread stability — spread_bps < spread_cap_bps
          5. Direction gate via l2_imbalance
        """
        # 1. Mandatory volatility lockout — never skip
        if self._regime.volatility_lockout(features):
            return None

        # 2. Accumulate ATR history
        atr_5m = features.get("atr_5m")
        if atr_5m is not None:
            self._atr_history.append(atr_5m)

        # Return None during warmup (insufficient history)
        if len(self._atr_history) < self._atr_window:
            return None

        if atr_5m is None:
            return None

        # 3. ATR compression check
        rolling_mean = sum(self._atr_history) / len(self._atr_history)
        if rolling_mean <= 0:
            return None
        compression_pct = atr_5m / rolling_mean
        if compression_pct >= self._compression_ratio:
            return None  # not compressed enough

        # 4. Spread stability check
        spread = features.get("spread_bps")
        if spread is None or spread >= self._spread_cap_bps:
            return None

        # 5. Direction gate via l2_imbalance (price-action mode falls back to EMA cross)
        imbalance = features.get("l2_imbalance")
        side = self._direction(imbalance, features)
        if side is None:
            return None
        imbalance = 0.0 if imbalance is None else imbalance

        # M2.3 — per-condition diagnostics, built from local vars (no extra reads).
        # Reaching here means every leaf passed, so met=True for all. target is the
        # live instance attribute (reflects config), signed for the tested side.
        imbalance_target = (
            self._imbalance_threshold if side == Side.LONG else -self._imbalance_threshold
        )
        entry_conditions = [
            ConditionStatus(
                name="compression",
                computed=round(compression_pct, 4),
                target=self._compression_ratio,
                met=True,
            ),
            ConditionStatus(
                name="spread_bps",
                computed=spread,
                target=self._spread_cap_bps,
                met=True,
            ),
            ConditionStatus(
                name="l2_imbalance",
                computed=imbalance,
                target=imbalance_target,
                met=True,
            ),
        ]

        direction = "LONG" if side == Side.LONG else "SHORT"
        return Signal(
            symbol=features.get("symbol", ""),
            side=side,
            size=self._default_size,
            confidence=self._confidence,
            setup_id=SETUP_ID,
            management_profile=self.management_profile_for(SETUP_ID),
            rationale=(
                f"Breakout {direction}: ATR compression {round(compression_pct, 3)}"
                f" < {self._compression_ratio}, spread {spread:.1f}bps,"
                f" imbalance {imbalance:.3f}"
            ),
            metadata={
                "atr_5m": atr_5m,
                "rolling_mean_atr": round(rolling_mean, 6),
                "compression_pct": round(compression_pct, 4),
                "spread_bps": spread,
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
            entry_conditions=entry_conditions,
        )

    def _direction(self, imbalance: float | None, features: dict) -> Side | None:
        """Resolve the breakout direction, or None for no conviction.

        Live (gates on): the sign of ``l2_imbalance`` beyond ``imbalance_threshold``;
        a None or neutral imbalance yields no signal — byte-identical to the prior
        inline gate. Price-action mode (gates off): ``l2_imbalance`` is unavailable
        on OHLC-only data, so direction falls back to the 5m EMA(9) vs EMA(21) cross.
        """
        if imbalance is not None:
            if imbalance > self._imbalance_threshold:
                return Side.LONG
            if imbalance < -self._imbalance_threshold:
                return Side.SHORT
            return None  # neutral imbalance — no directional conviction
        if self._require_microstructure_gates:
            return None  # live: no imbalance, no direction
        return self._ema_direction(features)

    def _ema_direction(self, features: dict) -> Side | None:
        """5m EMA(9) vs EMA(21) cross as the price-action direction proxy."""
        ema9 = features.get("ema9_5m")
        ema21 = features.get("ema21_5m")
        if ema9 is None or ema21 is None:
            return None
        if ema9 > ema21:
            return Side.LONG
        if ema9 < ema21:
            return Side.SHORT
        return None
