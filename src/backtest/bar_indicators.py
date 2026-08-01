"""Self-contained bar indicator maths for offline frequency estimation — C3.

Offline analysis only: pure functions over a plain ``Bar`` sequence, no
venue, no config, no I/O.

**Deliberately NOT the live indicators.** ``features/ta.py``'s streaming ADX/EMA are
the live+research parity path for anything that feeds a trade decision. These are
batch approximations that exist only to estimate how OFTEN a gate would fire over a
historical window — a frequency count, never an edge claim (see
``Docs/Strategy_Specs/STRAT-006-hl-15m-1h-book.md``). Keeping them separate from
``features/*`` is the point: nothing here may ever be mistaken for the number a
strategy trades on.

Lives in ``src/backtest/`` rather than ``src/research/`` because a top-level
script imports it, and the RESEARCH-001 §9 isolation guard treats all of
``scripts/`` as live code that may never import ``research``.

Extracted from ``scripts/estimate_setup_frequency.py`` so the script stays a thin
CLI over named units rather than one file mixing arithmetic, I/O, and argparse.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Bar:
    """One real, timestamped HL bar.

    ``open_ts_ms`` is the bar's REAL open time — NOT ``HLCandleSource``'s synthetic
    1-minute-spaced ``exchange_ts``, which exists only to satisfy the live
    ``CandleAggregator``'s clock and would misrepresent both elapsed days and
    bar-close identity here.
    """

    open_ts_ms: int
    open: float
    high: float
    low: float
    close: float


def true_range(prev_close: float, high: float, low: float) -> float:
    """Wilder's true range for one bar."""
    return max(high - low, abs(high - prev_close), abs(low - prev_close))


def ema(values: Sequence[float], period: int) -> list[float | None]:
    """EMA seeded with an SMA; ``None`` for every index before the seed is complete."""
    n = len(values)
    result: list[float | None] = [None] * n
    if n < period:
        return result
    k = 2.0 / (period + 1)
    seed = sum(values[:period]) / period
    result[period - 1] = seed
    for i in range(period, n):
        prev = result[i - 1]
        assert prev is not None
        result[i] = values[i] * k + prev * (1 - k)
    return result


def wilder_adx(bars: Sequence[Bar], period: int = 14) -> list[float | None]:
    """Wilder's ADX. Approximation for frequency estimation only (see module docstring)."""
    n = len(bars)
    adx: list[float | None] = [None] * n
    if n <= period * 2:
        return adx

    plus_dm = [0.0] * n
    minus_dm = [0.0] * n
    tr = [0.0] * n
    for i in range(1, n):
        up_move = bars[i].high - bars[i - 1].high
        down_move = bars[i - 1].low - bars[i].low
        plus_dm[i] = up_move if (up_move > down_move and up_move > 0) else 0.0
        minus_dm[i] = down_move if (down_move > up_move and down_move > 0) else 0.0
        tr[i] = true_range(bars[i - 1].close, bars[i].high, bars[i].low)

    atr: list[float | None] = [None] * n
    sm_plus: list[float | None] = [None] * n
    sm_minus: list[float | None] = [None] * n
    atr[period] = sum(tr[1 : period + 1])
    sm_plus[period] = sum(plus_dm[1 : period + 1])
    sm_minus[period] = sum(minus_dm[1 : period + 1])
    for i in range(period + 1, n):
        prev_atr = atr[i - 1]
        prev_plus = sm_plus[i - 1]
        prev_minus = sm_minus[i - 1]
        assert prev_atr is not None and prev_plus is not None and prev_minus is not None
        atr[i] = prev_atr - (prev_atr / period) + tr[i]
        sm_plus[i] = prev_plus - (prev_plus / period) + plus_dm[i]
        sm_minus[i] = prev_minus - (prev_minus / period) + minus_dm[i]

    dx: list[float | None] = [None] * n
    for i in range(period, n):
        a = atr[i]
        if a is None or a == 0:
            continue
        sp = sm_plus[i]
        sm = sm_minus[i]
        assert sp is not None and sm is not None
        pdi = 100.0 * (sp / a)
        mdi = 100.0 * (sm / a)
        denom = pdi + mdi
        dx[i] = 100.0 * abs(pdi - mdi) / denom if denom > 0 else 0.0

    first_adx_idx = period * 2
    if first_adx_idx >= n:
        return adx
    window = dx[period:first_adx_idx]
    if any(v is None for v in window):
        return adx
    adx[first_adx_idx - 1] = sum(v for v in window if v is not None) / len(window)
    for i in range(first_adx_idx, n):
        prev_adx = adx[i - 1]
        cur_dx = dx[i]
        if prev_adx is None or cur_dx is None:
            continue
        adx[i] = (prev_adx * (period - 1) + cur_dx) / period
    return adx
