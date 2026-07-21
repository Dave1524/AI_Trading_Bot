"""Structural range level primitives for the DoopieCash "5 levels" concept.

Provides:
  - RangeLevels: frozen snapshot of the five structural levels.
  - RollingRangeLevels: deque-backed rolling-window tracker.

Design notes
------------
The five levels are *mechanical quartiles* (interim implementation).
True structural support/resistance clustering for the "2 key levels either side"
now lives in ``features.volume_profile`` (volume-weighted POC / value area / nodes),
which shares this module's window and warmup so both families describe the same bars.
These quartile levels remain the ones live strategies consume.

Rolling window (NOT calendar-day) is the chosen approach: TZ-free, always warm
after range_min_bars, no engine re-architecture. A future `range_mode` knob
(`rolling` | `session_day`) could add Amsterdam-day anchoring — see the brief.

Fail-safe: all degenerate / missing inputs yield None, never raise.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

# Module-level defaults (match OnlineFeatureEngine ctor kwargs)
RANGE_WINDOW_BARS_DEFAULT: int = 1440  # ≈ 24h of 1m bars
RANGE_MIN_BARS_DEFAULT: int = 60  # minimum before levels are meaningful


@dataclass(frozen=True)
class RangeLevels:
    """Frozen snapshot of the DoopieCash 5-level structural range.

    Attributes:
        high:        Rolling window max (highest high).
        low:         Rolling window min (lowest low).
        mid:         Midpoint = (high + low) / 2.
        key_upper:   Upper key level = (high + mid) / 2.
        key_lower:   Lower key level = (mid + low) / 2.
        span_bps:    Range width in basis points = (high - low) / mid * 10_000.
    """

    high: float
    low: float
    mid: float
    key_upper: float
    key_lower: float
    span_bps: float

    def pct(self, price: float) -> float | None:
        """Price position within the range as a fraction in [0, 1].

        Returns (price - low) / (high - low).
        Returns None when span <= 0 (degenerate / zero-span range).
        In-range values are in [0, 1]; out-of-range is possible but not clamped.
        """
        span = self.high - self.low
        if span <= 0.0:
            return None
        return (price - self.low) / span


class RollingRangeLevels:
    """Rolling-window tracker that emits RangeLevels after min_bars samples.

    Backed by two deque(maxlen=window_bars) for highs and lows.
    O(window) per update — acceptable at 1m cadence (~24s worst case at 1440).
    Mirror of StreamingBBands simple-window style.

    Args:
        window_bars: Number of bars in the rolling window (default 1440 ≈ 24h).
        min_bars:    Minimum bars before any levels are returned (default 60).
    """

    def __init__(
        self,
        window_bars: int = RANGE_WINDOW_BARS_DEFAULT,
        min_bars: int = RANGE_MIN_BARS_DEFAULT,
    ) -> None:
        self._min_bars = min_bars
        self._highs: deque[float] = deque(maxlen=window_bars)
        self._lows: deque[float] = deque(maxlen=window_bars)

    def update(self, high: float, low: float) -> RangeLevels | None:
        """Ingest a closed bar's high and low; return RangeLevels or None.

        Levels are computed from the PRIOR window state (before the current bar
        is appended), so range_pct(close) > 1.0 when close exceeds the prior
        window high and < 0.0 when below the prior window low.  This is what
        breakout-detection strategies require.

        Returns None until >= min_bars samples existed BEFORE the current bar
        (i.e. the first non-None is returned on the (min_bars + 1)-th call).
        Never raises on degenerate inputs (e.g. high == low).
        """
        prior_count = len(self._highs)
        prior_h = max(self._highs) if prior_count > 0 else None
        prior_l = min(self._lows) if prior_count > 0 else None

        self._highs.append(high)
        self._lows.append(low)

        if prior_count < self._min_bars:
            return None

        h = prior_h
        l = prior_l
        mid = (h + l) / 2.0
        key_upper = (h + mid) / 2.0
        key_lower = (mid + l) / 2.0

        span = h - l
        # Avoid division by zero for degenerate zero-span range
        span_bps = (span / mid * 10_000) if mid != 0.0 else 0.0

        return RangeLevels(
            high=h,
            low=l,
            mid=mid,
            key_upper=key_upper,
            key_lower=key_lower,
            span_bps=span_bps,
        )
