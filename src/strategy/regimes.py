"""Regime filter: shared market-state gate for all HL strategies.

RegimeFilter classifies the current market as trending, ranging, or in a
volatility lockout that prevents all trading.

Trend/range timeframe (HL-PR-06 fix): the ADX trend/range axis reads the feature
named by ``regime_adx_key`` (default ``adx_1m`` for backward-compat). Regime is a
higher-timeframe structural concept — a 14-period ADX on 1-minute bars runs hot
inside an HTF range and mislabels it as a trend, which pinned the classifier
TRENDING and allocator-vetoed every range strategy (the zero-trades deadlock). The
live configs (``_DEFAULT_REGIME_CONFIG`` / ``_DEFAULT_STRATEGY_CONFIG``) set
``regime_adx_key="adx_15m"`` so the gate reads the 15m ADX. The volatility axis
(spread / atr_1m) stays on the 1m clock — that is an acute-risk lockout, not regime.
"""

from __future__ import annotations


class RegimeFilter:
    """Shared regime gate called by each strategy before entry logic.

    Config keys (all float, with defaults):
      regime_adx_key: "adx_1m"   — feature key for the trend/range ADX (live sets "adx_15m")
      adx_trend_min: 25.0        — ADX must exceed this for trend regime
      adx_range_max: 20.0        — ADX must be below this for range regime
      spread_bps_lockout: 20.0   — spread > this triggers volatility lockout
      vol_lockout_atr_bps: 100.0 — atr_1m/oracle_px*10_000 > this triggers lockout
    """

    def __init__(self, config: dict) -> None:
        self._adx_key: str = str(config.get("regime_adx_key", "adx_1m"))
        self._adx_trend_min: float = float(config.get("adx_trend_min", 25.0))
        self._adx_range_max: float = float(config.get("adx_range_max", 20.0))
        self._spread_bps_lockout: float = float(config.get("spread_bps_lockout", 20.0))
        self._vol_lockout_atr_bps: float = float(config.get("vol_lockout_atr_bps", 100.0))
        # Price-action toggle (backtest Phase 1). Default True = live path unchanged.
        self._require_microstructure_gates: bool = bool(
            config.get("require_microstructure_gates", True)
        )

    def volatility_lockout(self, features: dict) -> bool:
        """Return True when trading must halt due to high volatility or wide spread.

        MANDATORY: this check is non-optional per §6 Risk Notes.
        Must be called first in every strategy's on_bar() before any entry logic.

        Lockout triggers on:
          - spread_bps > spread_bps_lockout, OR
          - atr_1m / oracle_px * 10_000 > vol_lockout_atr_bps
        Returns False if required values are None (safe default: do not lockout on missing data).

        Price-action mode (``require_microstructure_gates=False``): both triggers
        are realtime-microstructure / M1-tuned gates that do not transfer to HTF
        OHLC research (a daily ATR routinely clears the 100-bps absolute floor),
        so the lockout is disabled. The live default applies both triggers.
        """
        if not self._require_microstructure_gates:
            return False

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

        Trend detection is ADX-only: ``features[regime_adx_key] > adx_trend_min``. An
        earlier version also required a strictly rising 15m EMA(20) slope, but
        ``ema20_15m`` only changes when a 15m bar closes, so the slope read exactly 0
        on most ticks and mislabelled strong trends as RANGE. ADX alone is the Wilder
        trend signal; the dead zone between ``adx_range_max`` and ``adx_trend_min``
        falls through to RANGE (conservative).

        Returns False if the configured ADX feature is None (warmup guard).
        """
        adx = features.get(self._adx_key)
        if adx is None:
            return False
        return adx > self._adx_trend_min

    def is_range(self, features: dict) -> bool:
        """Return True when the market is in a low-directional (range) regime.

        Condition: ``features[regime_adx_key] < adx_range_max``. Returns False if the
        configured ADX feature is None (warmup guard).
        """
        adx = features.get(self._adx_key)
        if adx is None:
            return False
        return adx < self._adx_range_max
