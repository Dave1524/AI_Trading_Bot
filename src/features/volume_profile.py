"""Volume-weighted structural levels — the market-profile replacement for quartiles.

Provides:
  - VolumeProfileLevels: frozen snapshot of POC / Value Area / volume nodes.
  - RollingVolumeProfile: deque-backed rolling-window tracker.

Design notes
------------
Where ``range_levels.RollingRangeLevels`` splits a rolling high/low window into
mechanical quartiles, this splits it by *where volume actually traded*: the Point
of Control (heaviest price), the Value Area bracketing a configurable majority of
window volume, and the price levels where volume thinned out (LVN) or spiked (HVN).

Each bar spreads its volume UNIFORMLY across the bins its [low, high] covers. At
1m a bar routinely spans several bins, so assigning the full volume to a single
point price (close, or hlc3) manufactures spurious POC spikes.

The two node arms use DIFFERENT statistics, and the asymmetry is deliberate: it
mirrors the asymmetry of the variable itself. Bin volume is bounded below by zero
and unbounded above, so:

  - HVN (unbounded direction) uses a z-score, ``vol >= mean + hvn_z*std``. Well
    defined, and "unusually thick" is exactly what a standard deviation measures.
  - LVN (bounded direction) is measured RELATIVE TO THE POC,
    ``vol <= lvn_poc_fraction * poc_volume``. A symmetric ``mean - z*std`` cannot
    work here: bin volume is right-skewed, so on any spiky profile std exceeds
    mean, the threshold goes negative, and no bin can ever clear it — the thin arm
    dies on exactly the profiles it exists to describe. That was Snag #65; the
    regression is pinned by ``test_lvn_fires_on_a_spiky_profile``.

Raising ``hvn_z`` makes the thick arm stricter; LOWERING ``lvn_poc_fraction`` makes
the thin arm stricter. They tighten in opposite directions — do not treat them as
one knob.

Levels are computed from the window state BEFORE the current bar is appended —
identical to ``RollingRangeLevels.update``. The two families must agree on which
bar is the last one included, or every comparison between them is off by one bar.

O(window x bins) per update (~72k float ops at 1440x50) — acceptable at 1m cadence,
mirroring the O(window) simple-window style of the other rolling features.

Fail-safe: all degenerate / missing inputs yield None, never raise.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from features.range_levels import RANGE_MIN_BARS_DEFAULT, RANGE_WINDOW_BARS_DEFAULT

# Module-level defaults (match OnlineFeatureEngine ctor kwargs)
VOLUME_PROFILE_BINS_DEFAULT: int = 50
VALUE_AREA_PCT_DEFAULT: float = 0.70
HVN_Z_DEFAULT: float = 1.0
LVN_POC_FRACTION_DEFAULT: float = 0.30

# A profile whose per-bin volumes differ only at float-rounding scale IS flat, so it
# has no statistically meaningful nodes. Comparing std against the mean (rather than
# against zero) keeps that judgement scale-free.
_FLAT_PROFILE_REL_TOL: float = 1e-9

# Two bins that are mathematically equal can differ by a float ULP depending on the
# order their contributions were summed. Bins within this relative distance of the peak
# are treated as tied for POC selection, so the deterministic nearest-mid tie-break —
# not summation noise — decides which one wins.
_TIE_REL_TOL: float = 1e-9


@dataclass(frozen=True)
class VolumeProfileLevels:
    """Frozen snapshot of the volume-weighted structural levels.

    Attributes:
        poc:        Point of Control — centre of the heaviest-volume price bin.
        vah:        Value Area High — upper edge of the value area.
        val:        Value Area Low — lower edge of the value area.
        lvn_above:  Nearest low-volume node above the POC (None when none qualifies).
        lvn_below:  Nearest low-volume node below the POC.
        hvn_above:  Nearest high-volume node above the POC.
        hvn_below:  Nearest high-volume node below the POC.
    """

    poc: float
    vah: float
    val: float
    lvn_above: float | None
    lvn_below: float | None
    hvn_above: float | None
    hvn_below: float | None


# The snapshot keys this family publishes. Kept beside the mapper so the live engine
# and the research builder cannot drift apart — divergence here IS train-serve skew.
VP_FEATURE_KEYS: tuple[str, ...] = (
    "vp_poc", "vp_vah", "vp_val",
    "vp_lvn_above", "vp_lvn_below", "vp_hvn_above", "vp_hvn_below",
)


def vp_feature_values(levels: VolumeProfileLevels | None) -> dict[str, float | None]:
    """Map levels onto the vp_* snapshot keys; all-None when unavailable.

    A None result means the window is in warmup or degenerate. Publishing None (rather
    than leaving the previous values in place) keeps the snapshot truthful: stale levels
    describe a window that no longer exists, and a consumer anchoring a stop to one
    would be trading a phantom level.
    """
    if levels is None:
        return dict.fromkeys(VP_FEATURE_KEYS)
    return {
        "vp_poc": levels.poc,
        "vp_vah": levels.vah,
        "vp_val": levels.val,
        "vp_lvn_above": levels.lvn_above,
        "vp_lvn_below": levels.lvn_below,
        "vp_hvn_above": levels.hvn_above,
        "vp_hvn_below": levels.hvn_below,
    }


class RollingVolumeProfile:
    """Rolling-window volume profile that emits VolumeProfileLevels after min_bars.

    Args:
        window_bars:       Bars in the rolling window (default 1440 ~ 24h).
        min_bars:          Minimum bars before any levels are returned (default 60).
        bins:              Price bins the window is divided into (default 50).
        value_area_pct:    Fraction of window volume the value area must hold (default 0.70).
        hvn_z:             Z-score above mean bin volume that marks a thick bin (default 1.0).
        lvn_poc_fraction:  Share of POC volume below which a bin is thin (default 0.30).
    """

    def __init__(
        self,
        window_bars: int = RANGE_WINDOW_BARS_DEFAULT,
        min_bars: int = RANGE_MIN_BARS_DEFAULT,
        *,
        bins: int = VOLUME_PROFILE_BINS_DEFAULT,
        value_area_pct: float = VALUE_AREA_PCT_DEFAULT,
        hvn_z: float = HVN_Z_DEFAULT,
        lvn_poc_fraction: float = LVN_POC_FRACTION_DEFAULT,
    ) -> None:
        self._min_bars = min_bars
        self._bins = bins
        self._value_area_pct = value_area_pct
        self._hvn_z = hvn_z
        self._lvn_poc_fraction = lvn_poc_fraction
        self._bars: deque[tuple[float, float, float]] = deque(maxlen=window_bars)

    def update(self, high: float, low: float, volume: float) -> VolumeProfileLevels | None:
        """Ingest a closed bar; return levels for the PRIOR window, or None.

        Returns None until >= min_bars samples existed BEFORE the current bar (the
        first non-None arrives on the (min_bars + 1)-th call), and on any degenerate
        window: zero price span or zero total volume. Never raises.
        """
        prior = list(self._bars)
        self._bars.append((high, low, volume))
        if len(prior) < self._min_bars:
            return None
        return self._levels(prior)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _levels(self, bars: list[tuple[float, float, float]]) -> VolumeProfileLevels | None:
        """Build the profile for one window; None when the window is degenerate."""
        window_low = min(low for _, low, _ in bars)
        window_high = max(high for high, _, _ in bars)
        span = window_high - window_low
        if span <= 0.0:
            return None

        width = span / self._bins
        volumes = self._bin_volumes(bars, window_low, width)
        total = sum(volumes)
        if total <= 0.0:
            return None

        poc_idx = self._poc_index(volumes, window_low, width, window_low + span / 2.0)
        low_idx, high_idx = self._value_area(volumes, poc_idx, total)
        return VolumeProfileLevels(
            poc=self._centre(poc_idx, window_low, width),
            vah=window_low + (high_idx + 1) * width,
            val=window_low + low_idx * width,
            **self._nodes(volumes, poc_idx, window_low, width),
        )

    def _bin_volumes(
        self, bars: list[tuple[float, float, float]], window_low: float, width: float
    ) -> list[float]:
        """Bin every bar's volume across the bins its [low, high] covers.

        A bar's interior (fully-covered) bins each receive the SAME constant mass, so
        instead of touching each of them (O(bins) per wide bar) we mark the run once in
        a difference array and resolve every run with a single prefix sum at the end.
        That turns the whole pass from O(window x bins) into O(window + bins) — the
        difference between a bar spanning all 50 bins costing 50 writes and costing 2.
        Only the two partial boundary bins are written per bar.
        """
        volumes = [0.0] * self._bins
        interior = [0.0] * (self._bins + 1)  # difference array for full-bin runs
        for high, low, volume in bars:
            if volume > 0.0:
                self._distribute(volumes, interior, high, low, volume, window_low, width)
        running = 0.0
        for idx in range(self._bins):
            running += interior[idx]
            volumes[idx] += running
        return volumes

    def _distribute(
        self,
        volumes: list[float],
        interior: list[float],
        high: float,
        low: float,
        volume: float,
        window_low: float,
        width: float,
    ) -> None:
        """Spread one bar's volume: partial boundary bins direct, full bins via `interior`."""
        bar_span = high - low
        if bar_span <= 0.0:
            volumes[self._index(low, window_low, width)] += volume
            return

        lo = self._index(low, window_low, width)
        hi = self._index(high, window_low, width)
        if lo == hi:
            volumes[lo] += volume
            return

        # Boundary bins get their fractional overlap; interior bins are fully covered.
        volumes[lo] += volume * ((window_low + (lo + 1) * width) - low) / bar_span
        volumes[hi] += volume * (high - (window_low + hi * width)) / bar_span
        if hi - 1 >= lo + 1:
            per_bin = volume * width / bar_span
            interior[lo + 1] += per_bin
            interior[hi] -= per_bin

    def _index(self, price: float, window_low: float, width: float) -> int:
        """Bin index containing price, clamped to the window (window_high lands in the last bin)."""
        return min(max(int((price - window_low) / width), 0), self._bins - 1)

    @staticmethod
    def _centre(idx: int, window_low: float, width: float) -> float:
        return window_low + (idx + 0.5) * width

    def _poc_index(
        self, volumes: list[float], window_low: float, width: float, window_mid: float
    ) -> int:
        """Heaviest bin; ties resolve to the bin nearest the window mid, then lowest index.

        "Heaviest" is judged within a relative tolerance: bins whose volume is within
        ``_TIE_REL_TOL`` of the peak are treated as tied and decided by the nearest-mid
        rule. Two bins that are mathematically equal can differ by a float ULP depending
        on the order their contributions were summed, and the POC must not swing on that
        noise — the tie-break is a deterministic contract the parity test depends on.
        """
        peak = max(volumes)
        cutoff = peak - abs(peak) * _TIE_REL_TOL
        return min(
            (i for i, v in enumerate(volumes) if v >= cutoff),
            key=lambda i: (abs(self._centre(i, window_low, width) - window_mid), i),
        )

    def _value_area(self, volumes: list[float], poc_idx: int, total: float) -> tuple[int, int]:
        """Expand from the POC toward the heavier neighbour until the target is met."""
        target = self._value_area_pct * total
        last = self._bins - 1
        low_idx = high_idx = poc_idx
        accumulated = volumes[poc_idx]

        while accumulated < target and (low_idx > 0 or high_idx < last):
            if self._extends_above(volumes, low_idx, high_idx, last):
                high_idx += 1
                accumulated += volumes[high_idx]
            else:
                low_idx -= 1
                accumulated += volumes[low_idx]
        return low_idx, high_idx

    @staticmethod
    def _extends_above(volumes: list[float], low_idx: int, high_idx: int, last: int) -> bool:
        """True when the next value-area bin should come from above. Ties go up (deterministic)."""
        if high_idx >= last:
            return False
        if low_idx <= 0:
            return True
        return volumes[high_idx + 1] >= volumes[low_idx - 1]

    def _nodes(
        self, volumes: list[float], poc_idx: int, window_low: float, width: float
    ) -> dict[str, float | None]:
        """Classify bins as thin (LVN) or thick (HVN); see the module docstring on the asymmetry."""
        mean = sum(volumes) / self._bins
        std = self._stdev(volumes, mean)
        if std <= abs(mean) * _FLAT_PROFILE_REL_TOL:
            return {"lvn_above": None, "lvn_below": None, "hvn_above": None, "hvn_below": None}

        thick = mean + self._hvn_z * std
        thin = self._lvn_poc_fraction * volumes[poc_idx]
        return {
            "lvn_above": self._nearest(volumes, poc_idx, 1, lambda v: v <= thin, window_low, width),
            "lvn_below": self._nearest(volumes, poc_idx, -1, lambda v: v <= thin, window_low, width),
            "hvn_above": self._nearest(volumes, poc_idx, 1, lambda v: v >= thick, window_low, width),
            "hvn_below": self._nearest(volumes, poc_idx, -1, lambda v: v >= thick, window_low, width),
        }

    @staticmethod
    def _stdev(volumes: list[float], mean: float) -> float:
        return math.sqrt(sum((v - mean) ** 2 for v in volumes) / len(volumes))

    def _nearest(
        self,
        volumes: list[float],
        poc_idx: int,
        step: int,
        qualifies: Callable[[float], bool],
        window_low: float,
        width: float,
    ) -> float | None:
        """Walk away from the POC in one direction; return the first qualifying bin centre."""
        idx = poc_idx + step
        while 0 <= idx < self._bins:
            if qualifies(volumes[idx]):
                return self._centre(idx, window_low, width)
            idx += step
        return None
