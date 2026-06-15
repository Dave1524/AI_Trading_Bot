"""Mean reversion strategy for Hyperliquid.

Entry conditions:
  - RegimeFilter: no volatility lockout, is_range regime
  - Realized vol proxy (atr_1m / oracle_px * 10_000) < vol_cap_bps
  - Price deviation from VWAP exceeds z * ATR(14)
  - l2_imbalance confirms direction (positive for LONG, negative for SHORT)

Price approximation: oracle_px used as "1m close" (from activeAssetCtx events;
falls back to mark_px if oracle_px is None).
"""

from __future__ import annotations

from domain.types import Side
from strategy.base import BaseStrategy, ConditionStatus, Signal
from strategy.base import BaseStrategy, Signal
from strategy.meta import StrategyMeta
from strategy.regime_classifier import REGIME_RANGE
from strategy.regimes import RegimeFilter
from strategy.registry import register

SETUP_ID = "hl_mean_reversion"

_META = StrategyMeta(
    setup_id=SETUP_ID,
    display_name="Mean Reversion",
    family="meanrev",
    valid_regimes=(REGIME_RANGE,),
    capital_pct=0.30,
    management_profile_key=SETUP_ID,
)


@register(_META)
class MeanReversionStrategy(BaseStrategy):
    """Mean reversion: VWAP-deviation + exhaustion proxy.

    Config keys (with defaults):
      z_threshold: 1.5       — price must be > z*ATR from VWAP
      vol_cap_bps: 100.0     — realized vol proxy bps cap
      imbalance_min: 0.05    — min |l2_imbalance| for direction confirmation
      confidence: 0.60       — fixed signal confidence
      default_size: 1.0      — placeholder size; position sizing in HL-PR-09
      adx_range_max: 20.0    — passed through to RegimeFilter
      spread_bps_lockout: 20.0
      vol_lockout_atr_bps: 100.0
    """

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self._regime = RegimeFilter(config)
        self._z_threshold: float = float(config.get("z_threshold", 1.5))
        self._vol_cap_bps: float = float(config.get("vol_cap_bps", 100.0))
        self._imbalance_min: float = float(config.get("imbalance_min", 0.05))
        self._confidence: float = float(config.get("confidence", 0.60))
        self._default_size: float = float(config.get("default_size", 1.0))

    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate features and return a LONG or SHORT signal, or None.

        Order of checks (mandatory):
          1. volatility_lockout — always first; returns None if True
          2. is_range regime — returns None if False (NOTE: uses adx_1m as proxy)
          3. Realized vol check — returns None if too volatile
          4. VWAP deviation check — determine direction candidate
          5. l2_imbalance direction confirmation
        """
        # 1. Mandatory volatility lockout — never skip
        if self._regime.volatility_lockout(features):
            return None

        # 2. Range regime gate
        # NOTE: using adx_1m as proxy for 15m ADX — adx_15m not computed by OnlineFeatureEngine (HL-PR-06 gap)
        if not self._regime.is_range(features):
            return None

        # Resolve current price: prefer oracle_px, fall back to mark_px
        oracle_px = features.get("oracle_px")
        mark_px = features.get("mark_px")
        current_px = oracle_px if oracle_px is not None else mark_px
        if current_px is None or current_px <= 0:
            return None

        atr_1m = features.get("atr_1m")
        vwap_1m = features.get("vwap_1m")
        if atr_1m is None or vwap_1m is None:
            return None

        # 3. Realized vol check: atr_1m / current_px * 10_000 < vol_cap_bps
        realized_vol_bps = atr_1m / current_px * 10_000.0
        if realized_vol_bps >= self._vol_cap_bps:
            return None

        # 4. VWAP deviation to determine direction candidate
        deviation = current_px - vwap_1m
        deviation_bps = deviation / current_px * 10_000.0
        z_band = self._z_threshold * atr_1m

        if current_px < vwap_1m - z_band:
            candidate_side = Side.LONG
        elif current_px > vwap_1m + z_band:
            candidate_side = Side.SHORT
        else:
            return None  # price within VWAP band — no mean-reversion signal

        # 5. l2_imbalance direction confirmation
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
                name="is_range",
                computed=adx_1m,
                target=self._regime._adx_range_max,
                met=True,
            ),
            ConditionStatus(
                name="realized_vol_bps",
                computed=round(realized_vol_bps, 2),
                target=self._vol_cap_bps,
                met=True,
            ),
            ConditionStatus(
                name="l2_imbalance",
                computed=imbalance,
                target=imbalance_target,
                met=True,
            ),
        ]

        direction = "above" if candidate_side == Side.SHORT else "below"
        return Signal(
            symbol=features.get("symbol", ""),
            side=candidate_side,
            size=self._default_size,
            confidence=self._confidence,
            setup_id=SETUP_ID,
            management_profile=self.management_profile_for(SETUP_ID),
            rationale=(
                f"Mean reversion {candidate_side.value}: price {round(deviation_bps, 1)} bps "
                f"{direction} VWAP, range regime, imbalance {round(imbalance, 3)}"
            ),
            metadata={
                "oracle_px": current_px,
                "vwap_1m": vwap_1m,
                "atr_1m": atr_1m,
                "l2_imbalance": imbalance,
                "deviation_bps": round(deviation_bps, 2),
            },
            exchange_ts=features.get("updated_ts_ms", 0) or 0,
            entry_conditions=entry_conditions,
        )
