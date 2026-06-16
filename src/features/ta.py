"""Streaming TA indicator implementations for the online feature engine.

All classes follow the same contract:
  - .update(...) → value or None
  - Returns None during warmup (never 0.0)
  - Thread-safe only if used from a single thread (no locking)
"""

from __future__ import annotations

import math


class StreamingATR:
    """Wilder's Average True Range.

    Returns None until `period` True Range values have been accumulated.
    Warmup: first ATR = simple mean of first `period` TRs.
    Thereafter: Wilder smoothing (period-1)/period * prev + 1/period * TR.
    """

    def __init__(self, period: int = 14) -> None:
        self._period = period
        self._trs: list[float] = []
        self._atr: float | None = None

    def update(self, high: float, low: float, prev_close: float | None) -> float | None:
        if prev_close is None:
            tr = high - low
        else:
            tr = max(high - low, abs(high - prev_close), abs(low - prev_close))

        if self._atr is None:
            self._trs.append(tr)
            if len(self._trs) >= self._period:
                self._atr = sum(self._trs) / len(self._trs)
            return self._atr

        # Wilder's smoothing
        self._atr = (self._atr * (self._period - 1) + tr) / self._period
        return self._atr


class StreamingEMA:
    """Exponential Moving Average with standard alpha = 2/(period+1).

    Warmup: first EMA = simple mean of first `period` values.
    Returns None until `period` values have been seen.
    """

    def __init__(self, period: int) -> None:
        self._period = period
        self._alpha = 2.0 / (period + 1)
        self._warmup: list[float] = []
        self._ema: float | None = None

    def update(self, value: float) -> float | None:
        if self._ema is None:
            self._warmup.append(value)
            if len(self._warmup) >= self._period:
                self._ema = sum(self._warmup) / len(self._warmup)
            return self._ema

        self._ema = self._ema + self._alpha * (value - self._ema)
        return self._ema


class StreamingVWAP:
    """Cumulative Volume-Weighted Average Price.

    Resets accumulate until .reset() is called (caller responsibility).
    Returns None if total volume is zero.
    """

    def __init__(self) -> None:
        self._cum_pv: float = 0.0
        self._cum_vol: float = 0.0

    def update(self, price: float, volume: float) -> float | None:
        self._cum_pv += price * volume
        self._cum_vol += volume
        if self._cum_vol == 0.0:
            return None
        return self._cum_pv / self._cum_vol

    def reset(self) -> None:
        self._cum_pv = 0.0
        self._cum_vol = 0.0


class StreamingADX:
    """Wilder's Average Directional Index.

    Returns None until approximately 2 * period bars have been processed.
    Phase 0: accumulate first `period` TR/DM values for Wilder initialisation.
    Phase 1: collect `period` DX values for the initial ADX SMA.
    Phase 2: smooth ADX via Wilder's method.
    """

    def __init__(self, period: int = 14) -> None:
        self._period = period
        self._prev_high: float | None = None
        self._prev_low: float | None = None
        # Phase 0 accumulators
        self._init_trs: list[float] = []
        self._init_plus_dms: list[float] = []
        self._init_minus_dms: list[float] = []
        # Smoothed values (set at end of phase 0)
        self._s_tr: float | None = None
        self._s_plus_dm: float | None = None
        self._s_minus_dm: float | None = None
        # Phase 1: collect DX for ADX initialisation
        self._init_dxs: list[float] = []
        # ADX value (set at end of phase 1)
        self._adx: float | None = None
        self._phase: int = 0  # 0 → 1 → 2

    def update(self, high: float, low: float, prev_close: float | None) -> float | None:
        # Store first bar's high/low as reference; can't compute DM yet
        if self._prev_high is None:
            self._prev_high = high
            self._prev_low = low
            return None

        # True Range
        if prev_close is not None:
            tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        else:
            tr = high - low

        # Directional Movement
        up_move = high - self._prev_high
        down_move = self._prev_low - low
        plus_dm = max(up_move, 0.0) if up_move > down_move else 0.0
        minus_dm = max(down_move, 0.0) if down_move > up_move else 0.0

        self._prev_high = high
        self._prev_low = low

        if self._phase == 0:
            self._init_trs.append(tr)
            self._init_plus_dms.append(plus_dm)
            self._init_minus_dms.append(minus_dm)
            if len(self._init_trs) >= self._period:
                # Wilder initial smoothed values = sum of first period
                self._s_tr = sum(self._init_trs)
                self._s_plus_dm = sum(self._init_plus_dms)
                self._s_minus_dm = sum(self._init_minus_dms)
                self._phase = 1
            return None

        # Wilder's smoothing: new = prev - prev/period + current
        assert self._s_tr is not None
        self._s_tr = self._s_tr - self._s_tr / self._period + tr
        self._s_plus_dm = self._s_plus_dm - self._s_plus_dm / self._period + plus_dm  # type: ignore[operator]
        self._s_minus_dm = self._s_minus_dm - self._s_minus_dm / self._period + minus_dm  # type: ignore[operator]

        if self._s_tr == 0.0:
            return self._adx

        plus_di = 100.0 * self._s_plus_dm / self._s_tr  # type: ignore[operator]
        minus_di = 100.0 * self._s_minus_dm / self._s_tr  # type: ignore[operator]
        di_sum = plus_di + minus_di
        dx = 100.0 * abs(plus_di - minus_di) / di_sum if di_sum != 0.0 else 0.0

        if self._phase == 1:
            self._init_dxs.append(dx)
            if len(self._init_dxs) >= self._period:
                self._adx = sum(self._init_dxs) / self._period
                self._phase = 2
            return None

        # Phase 2: Wilder smoothing of ADX
        assert self._adx is not None
        self._adx = (self._adx * (self._period - 1) + dx) / self._period
        return self._adx


class StreamingBBands:
    """Bollinger Bands using a rolling SMA window.

    Returns (upper, middle, lower) tuple or None during warmup.
    Uses population std dev (divided by N, not N-1).
    """

    def __init__(self, period: int = 20, num_std: float = 2.0) -> None:
        self._period = period
        self._num_std = num_std
        self._window: list[float] = []

    def update(self, value: float) -> tuple[float, float, float] | None:
        self._window.append(value)
        if len(self._window) > self._period:
            self._window.pop(0)

        if len(self._window) < self._period:
            return None

        mean = sum(self._window) / self._period
        variance = sum((x - mean) ** 2 for x in self._window) / self._period
        std = math.sqrt(variance)

        return (mean + self._num_std * std, mean, mean - self._num_std * std)


class StreamingSMA:
    """Simple Moving Average using a rolling window.

    Mirrors StreamingBBands window handling.
    Returns None until `period` samples have been seen; else the mean.
    """

    def __init__(self, period: int) -> None:
        self._period = period
        self._window: list[float] = []

    def update(self, value: float) -> float | None:
        self._window.append(value)
        if len(self._window) > self._period:
            self._window.pop(0)

        if len(self._window) < self._period:
            return None

        return sum(self._window) / self._period
