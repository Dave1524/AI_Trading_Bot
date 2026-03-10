"""Regime filter: shared market-state gate for all HL strategies.

RegimeFilter classifies the current market as trending, ranging, or in a
volatility lockout that prevents all trading.

ADX approximation: using adx_1m as proxy for 15m ADX — adx_15m is not computed
by OnlineFeatureEngine (HL-PR-06 gap). This is a documented approximation.
"""

from __future__ import annotations


class RegimeFilter:
    """Shared regime gate called by each strategy before entry logic.

    Config keys (all float, with defaults):
      adx_trend_min: 25.0        — ADX must exceed this for trend regime
      adx_range_max: 20.0        — ADX must be below this for range regime
      spread_bps_lockout: 20.0   — spread > this triggers volatility lockout
      vol_lockout_atr_bps: 100.0 — atr_1m/oracle_px*10_000 > this triggers lockout
    """

    def __init__(self, config: dict) -> None:
        self._adx_trend_min: float = float(config.get("adx_trend_min", 25.0))
        self._adx_range_max: float = float(config.get("adx_range_max", 20.0))
        self._spread_bps_lockout: float = float(config.get("spread_bps_lockout", 20.0))
        self._vol_lockout_atr_bps: float = float(config.get("vol_lockout_atr_bps", 100.0))
        # Internal state for 15m EMA(20) slope tracking
        self._prev_ema20_15m: float | None = None

    def volatility_lockout(self, features: dict) -> bool:
        """Return True when trading must halt due to high volatility or wide spread.

        MANDATORY: this check is non-optional per §6 Risk Notes.
        Must be called first in every strategy's on_bar() before any entry logic.

        Lockout triggers on:
          - spread_bps > spread_bps_lockout, OR
          - atr_1m / oracle_px * 10_000 > vol_lockout_atr_bps
        Returns False if required values are None (safe default: do not lockout on missing data).
        """
        spread = features.get("spread_bps")
        if spread is not None and spread > self._spread_bps_lockout:
            return True

        atr_1m = features.get("atr_1m")
        oracle_px = features.get("oracle_px")
        if atr_1m is not None and oracle_px is not None and oracle_px > 0:
            realized_vol_bps = atr_1m / oracle_px * 10_000.0
            if realized_vol_bps > self._vol_lockout_atr_bps:
                return True

        return False

    def is_trend(self, features: dict) -> bool:
        """Return True when the market is in a trend regime.

        Conditions:
          - adx_1m > adx_trend_min  (NOTE: using adx_1m as proxy for 15m ADX)
          - ema20_15m slope > 0 (current > previous call's value)

        Returns False if adx_1m or ema20_15m is None (warmup guard).
        Updates _prev_ema20_15m on every call.
        """
        # NOTE: using adx_1m as proxy for 15m ADX — adx_15m not computed by OnlineFeatureEngine (HL-PR-06 gap)
        adx = features.get("adx_1m")
        ema20_15m = features.get("ema20_15m")

        # Update slope tracker regardless of return value
        prev = self._prev_ema20_15m
        self._prev_ema20_15m = ema20_15m

        if adx is None or ema20_15m is None:
            return False

        if adx <= self._adx_trend_min:
            return False

        # Slope check: need a previous value to compare
        if prev is None:
            return False

        return ema20_15m > prev

    def is_range(self, features: dict) -> bool:
        """Return True when the market is in a low-directional (range) regime.

        Condition: adx_1m < adx_range_max
        NOTE: using adx_1m as proxy for 15m ADX — adx_15m not computed by OnlineFeatureEngine (HL-PR-06 gap)

        Returns False if adx_1m is None (warmup guard).
        """
        adx = features.get("adx_1m")
        if adx is None:
            return False
        return adx < self._adx_range_max
