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
    atr_pct: float         # features[regime_atr_key] / oracle_px * 10_000 (bps)
    atr_percentile: float  # 0..100 rank of atr_pct within the window; -1.0 until min_samples
    confidence: float      # bounded [0, 1]


class RegimeClassifier:
    """Stateful per-symbol classifier. See module docstring.

    config (dict, all optional — defaults match RegimeFilter / _DEFAULT_REGIME_CONFIG):
      adx_trend_min=25.0, adx_range_max=20.0, spread_bps_lockout=20.0,
      vol_lockout_atr_bps=100.0, vol_atr_percentile=80.0, vol_rel_spike_mult=1.8,
      regime_atr_window=100, regime_atr_min_samples=20,
      regime_atr_key="atr_1m"          — feature key for the ATR-percentile axis (live "atr_15m")
      regime_volatile_exit_bars=3      — consecutive non-spike samples before VOLATILE clears
    """

    def __init__(self, config: dict) -> None:
        self._filter = RegimeFilter(config)
        self._adx_key = str(config.get("regime_adx_key", "adx_1m"))
        self._atr_key = str(config.get("regime_atr_key", "atr_1m"))
        self._vol_atr_percentile = float(config.get("vol_atr_percentile", 80.0))
        self._vol_lockout_atr_bps = float(config.get("vol_lockout_atr_bps", 100.0))
        self._vol_rel_spike_mult = float(config.get("vol_rel_spike_mult", 1.8))
        self._adx_range_max = float(config.get("adx_range_max", 20.0))
        self._min_samples = int(config.get("regime_atr_min_samples", 20))
        window = int(config.get("regime_atr_window", 100))
        self._atr_window: deque[float] = deque(maxlen=window)
        self._volatile_exit_bars = int(config.get("regime_volatile_exit_bars", 3))
        self._last_atr_value: float | None = None
        # Hysteresis: count of consecutive non-spike samples since the last VOLATILE
        # trigger. Seeded to _volatile_exit_bars so a cold start (no prior spike) is
        # already "cleared" and is never held VOLATILE by the exit-bar counter.
        self._consecutive_below: int = self._volatile_exit_bars

    def classify(self, features: dict) -> RegimeDecision | None:
        atr_raw = features.get(self._atr_key)
        oracle_px = features.get("oracle_px")
        adx = features.get(self._adx_key)
        if adx is None or atr_raw is None or not oracle_px:
            return None

        atr_pct = float(atr_raw) / oracle_px * _BPS

        # Append only when the value changes (a new HTF bar closed). The agent's 60 s
        # cycle re-reads the same atr_15m ~15 times per 15m bar; appending each one
        # would collapse the 25 h window into ~100 minutes of duplicates.
        if atr_pct != self._last_atr_value:
            self._atr_window.append(atr_pct)
            self._last_atr_value = atr_pct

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
        """VOLATILE gate with exit hysteresis.

        A genuine spike (absolute lockout, or rank >= percentile AND >= spike_mult ×
        median) trips VOLATILE and resets the exit counter. Once VOLATILE, the gate
        holds until ``regime_volatile_exit_bars`` consecutive non-spike samples — one
        below-threshold 15m bar must not flicker the regime back to TRENDING.
        """
        if self._filter.volatility_lockout(features):
            self._consecutive_below = 0
            return True
        # Rank alone conflates a trend's natural ATR expansion with toxic chop: in a
        # clean trend the current bar is routinely in the top of its own window
        # without the tape being volatile. Require a genuine spike — rank past the
        # percentile AND >= vol_rel_spike_mult × the window median.
        triggered = (
            atr_percentile >= 0.0
            and atr_percentile >= self._vol_atr_percentile
            and atr_pct >= self._vol_rel_spike_mult * self._window_median()
        )
        if triggered:
            self._consecutive_below = 0
            return True
        self._consecutive_below = min(self._consecutive_below + 1, self._volatile_exit_bars)
        return self._consecutive_below < self._volatile_exit_bars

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
