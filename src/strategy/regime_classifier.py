"""Per-symbol regime classifier (Story 231).

Wraps the shared ``RegimeFilter`` (trend / range / volatility-lockout gate) and adds
a rolling ATR-percentile window so a relative volatility spike — one that stays under
the absolute lockout threshold but out-ranks recent history — still classifies as
VOLATILE. Pure logic: no Redis, no I/O, no logging side-effects. ONE instance per
symbol (``RegimeFilter`` tracks the 15m EMA(20) slope; this also tracks the window).
"""

from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass

from strategy.regimes import RegimeFilter

REGIME_TRENDING = "TRENDING"
REGIME_RANGE = "RANGE"
REGIME_VOLATILE = "VOLATILE"

_BPS = 10_000.0


@dataclass
class RegimeDecision:
    regime: str            # TRENDING | RANGE | VOLATILE
    adx: float             # the regime_adx_key feature (live: adx_15m — HL-PR-06 fix)
    atr_pct: float         # atr_1m / oracle_px * 10_000 (bps)
    atr_percentile: float  # 0..100 rank of atr_pct within the window; -1.0 until min_samples
    confidence: float      # bounded [0, 1]


class RegimeClassifier:
    """Stateful per-symbol classifier. See module docstring.

    config (dict, all optional — defaults match RegimeFilter / _DEFAULT_REGIME_CONFIG):
      adx_trend_min=25.0, adx_range_max=20.0, spread_bps_lockout=20.0,
      vol_lockout_atr_bps=100.0, vol_atr_percentile=80.0, vol_rel_spike_mult=1.8,
      regime_atr_window=100, regime_atr_min_samples=20
    """

    def __init__(self, config: dict) -> None:
        self._filter = RegimeFilter(config)
        self._adx_key = str(config.get("regime_adx_key", "adx_1m"))
        self._vol_atr_percentile = float(config.get("vol_atr_percentile", 80.0))
        self._vol_lockout_atr_bps = float(config.get("vol_lockout_atr_bps", 100.0))
        self._vol_rel_spike_mult = float(config.get("vol_rel_spike_mult", 1.8))
        self._adx_range_max = float(config.get("adx_range_max", 20.0))
        self._min_samples = int(config.get("regime_atr_min_samples", 20))
        window = int(config.get("regime_atr_window", 100))
        self._atr_window: deque[float] = deque(maxlen=window)

    def classify(self, features: dict) -> RegimeDecision | None:
        adx = features.get(self._adx_key)
        atr_1m = features.get("atr_1m")
        oracle_px = features.get("oracle_px")
        if adx is None or atr_1m is None or not oracle_px:
            return None

        atr_pct = atr_1m / oracle_px * _BPS
        self._atr_window.append(atr_pct)
        atr_percentile = self._compute_percentile(atr_pct)

        regime = self._classify_regime(features, atr_pct, atr_percentile)
        return RegimeDecision(
            regime=regime,
            adx=float(adx),
            atr_pct=atr_pct,
            atr_percentile=atr_percentile,
            confidence=self._confidence(regime, float(adx), atr_pct, atr_percentile),
        )

    def _compute_percentile(self, atr_pct: float) -> float:
        """Rank of ``atr_pct`` within the post-append window; -1.0 until min_samples.

        Computed on the filled window INCLUDING the current sample so a spike ranks
        against history rather than a partial window.
        """
        window = self._atr_window
        if len(window) < self._min_samples:
            return -1.0
        at_or_below = sum(1 for v in window if v <= atr_pct)
        return 100.0 * at_or_below / len(window)

    def _classify_regime(self, features: dict, atr_pct: float, atr_percentile: float) -> str:
        if self._is_volatile(features, atr_pct, atr_percentile):
            return REGIME_VOLATILE
        if self._filter.is_trend(features):
            return REGIME_TRENDING
        if self._filter.is_range(features):
            return REGIME_RANGE
        # Dead zone (adx_range_max <= adx <= adx_trend_min): no confirmed trend, not a
        # clean range. Resolved to RANGE on purpose — the conservative default activates
        # the mean-reversion book rather than trend-following in ambiguous structure.
        return REGIME_RANGE

    def _is_volatile(self, features: dict, atr_pct: float, atr_percentile: float) -> bool:
        if self._filter.volatility_lockout(features):
            return True
        if atr_percentile < 0.0 or atr_percentile < self._vol_atr_percentile:
            return False
        # Rank alone conflates a trend's natural ATR expansion with toxic chop:
        # in a clean trend the current bar is routinely in the top of its own
        # window without the tape being volatile. Require a genuine spike — the
        # bar must also be >= vol_rel_spike_mult × the window median.
        return atr_pct >= self._vol_rel_spike_mult * self._window_median()

    def _window_median(self) -> float:
        """Median of the post-append ATR window; 0.0 when empty (warmup-guarded)."""
        return statistics.median(self._atr_window) if self._atr_window else 0.0

    def _confidence(
        self, regime: str, adx: float, atr_pct: float, atr_percentile: float
    ) -> float:
        if regime == REGIME_VOLATILE:
            pct_component = atr_percentile / 100.0 if atr_percentile >= 0.0 else 0.0
            return min(1.0, max(pct_component, atr_pct / self._vol_lockout_atr_bps))
        if regime == REGIME_TRENDING:
            return min(1.0, adx / 50.0)
        return max(0.3, min(1.0, 1.0 - adx / self._adx_range_max))
