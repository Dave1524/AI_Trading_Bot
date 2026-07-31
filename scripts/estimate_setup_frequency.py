#!/usr/bin/env python
"""Frequency estimator for the C3 15m/1h middle-book candidates.

Estimates EXPECTED GATE-PASSES/DAY for a candidate spec (Docs/Strategy_Specs/
STRAT-007, STRAT-008) from REAL Hyperliquid bar history — NOT Yahoo, NOT
synthetic data. This counts how often a candidate's entry-gate conditions are
satisfied at bar close; it does NOT simulate orders, stops, or P&L. A gate pass
UPPER-BOUNDS trade count (some passes would still be vetoed downstream by the
risk agent's edge-vs-cost / no-trade-zone / VOLATILE gates) — it is not an edge
claim. See Docs/Strategy_Specs/STRAT-006-hl-15m-1h-book.md "Notes / limitations".

Data source: HLCandleSource (src/backtest/hl_source.py) over the real HL
``candleSnapshot`` endpoint. Self-inserts ``src/`` on ``sys.path`` the same way
``scripts/run_backtest.py`` does, so it runs standalone: ``python
scripts/estimate_setup_frequency.py ...``.

Snag #47 trap (sub-interval tick re-delivery inflates frequency ~60x): every
counting path in this module funnels through ``dedupe_bar_evaluations``, which
collapses to ONE verdict per (symbol, bar_close_ts_ms) no matter how many times
that bar was delivered. See ``tests/unit/test_estimate_setup_frequency.py``.

The gate logic below (``_candidate_range_reversion`` / ``_candidate_trend_pullback``)
is a PURE NUMERICAL APPROXIMATION of each candidate's WHAT-level spec, written
for frequency estimation only — it is NOT the eventual implementation (C4 owns
that; specs describe WHAT, not HOW). Two things it deliberately cannot model,
because this OHLC-only source carries neither:
  1. the live order-book l2_imbalance confirmation each candidate's spec also
     requires (STRAT-007 falling-knife gate / STRAT-008 direction confirm);
  2. the live ``adx_15m`` regime feed each candidate actually reads in
     production (``regime_adx_key``) — here ADX is instead computed on the
     candidate's OWN bar interval as a same-shape proxy.
Both omissions can only ADD false gate-passes relative to the live gate stack,
so every number this script prints is an UPPER BOUND, never a lower one.

CLI:
    python scripts/estimate_setup_frequency.py --candidate range_reversion \\
        --symbols BTC ETH --interval 15m --start 2026-06-09 --end 2026-07-30

    python scripts/estimate_setup_frequency.py --candidate trend_pullback \\
        --symbols BTC ETH --interval 1h --start 2026-01-04 --end 2026-07-30
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from backtest.hl_source import HLCandleSource  # noqa: E402

_MS_PER_DAY = 86_400_000.0

_INTERVAL_SECONDS: dict[str, int] = {
    "15m": 900,
    "1h": 3_600,
}


# =============================================================================
# Pure counting primitives (unit tested — tests/unit/test_estimate_setup_frequency.py)
# =============================================================================


@dataclass(frozen=True)
class GateEvaluation:
    """One gate verdict for one symbol at one bar close."""

    symbol: str
    bar_close_ts_ms: int
    passed: bool


def dedupe_bar_evaluations(evaluations: Iterable[GateEvaluation]) -> list[GateEvaluation]:
    """Collapse to ONE verdict per (symbol, bar_close_ts_ms) — last write wins.

    Snag #47: an evaluation source can re-deliver the same closed bar (retried
    page fetches, a live tick flood, a WS snapshot re-send). Every counting
    function below routes through this first, so a re-delivered bar can never
    count twice.
    """
    seen: dict[tuple[str, int], bool] = {}
    for ev in evaluations:
        seen[(ev.symbol, ev.bar_close_ts_ms)] = ev.passed
    return [
        GateEvaluation(symbol=sym, bar_close_ts_ms=ts, passed=passed)
        for (sym, ts), passed in seen.items()
    ]


def count_gate_passes(evaluations: Iterable[GateEvaluation]) -> int:
    """Distinct-bar-close gate-pass count (dedupe applied first)."""
    return sum(1 for ev in dedupe_bar_evaluations(evaluations) if ev.passed)


def count_distinct_bars(evaluations: Iterable[GateEvaluation]) -> int:
    """Distinct bar-close count (dedupe applied first) — the evaluation denominator."""
    return len(dedupe_bar_evaluations(evaluations))


def days_covered(start_ts_ms: int, end_ts_ms: int) -> float:
    """Calendar days spanned by [start_ts_ms, end_ts_ms]. 0.0 if end <= start."""
    if end_ts_ms <= start_ts_ms:
        return 0.0
    return (end_ts_ms - start_ts_ms) / _MS_PER_DAY


def trades_per_day(gate_passes: int, days: float) -> float:
    """gate_passes / days. 0.0 (never raises) when days <= 0."""
    if days <= 0:
        return 0.0
    return gate_passes / days


# =============================================================================
# Real-bar loading (via backtest.hl_source.HLCandleSource — real HL bars only)
# =============================================================================


@dataclass(frozen=True)
class Bar:
    """One real, timestamped HL bar (open_ts_ms is the bar's REAL open time —
    NOT HLCandleSource's synthetic 1-minute-spaced exchange_ts, which exists
    only to satisfy the live CandleAggregator's clock and would misrepresent
    both elapsed days and bar-close identity here)."""

    open_ts_ms: int
    open: float
    high: float
    low: float
    close: float


def load_real_bars(symbol: str, interval: str, start: str, end: str) -> list[Bar]:
    """Fetch real HL bars for ``symbol``/``interval`` in [start, end) via HLCandleSource.

    Reuses ``HLCandleSource``'s injectable venue seam + paginated, de-duplicated
    fetch (``_fetch_rows``) for the REAL row timestamps — ``HLCandleSource.events()``
    itself only yields synthetic-ts ``Candle`` objects (see ``Bar`` docstring),
    which is the right shape for feeding the live pipeline but the wrong shape
    for a real elapsed-time / bar-identity count.
    """
    source = HLCandleSource(symbol, start, end, interval=interval)
    rows = source._fetch_rows()  # noqa: SLF001 — see docstring: need REAL row 't'
    bars: list[Bar] = []
    for row in rows:
        try:
            bars.append(
                Bar(
                    open_ts_ms=int(row["t"]),
                    open=float(row["o"]),
                    high=float(row["h"]),
                    low=float(row["l"]),
                    close=float(row["c"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    bars.sort(key=lambda b: b.open_ts_ms)
    return bars


# =============================================================================
# Indicator primitives (simple, self-contained — approximation only, see module docstring)
# =============================================================================


def _true_range(prev_close: float, high: float, low: float) -> float:
    return max(high - low, abs(high - prev_close), abs(low - prev_close))


def _ema(values: Sequence[float], period: int) -> list[float | None]:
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


def _wilder_adx(bars: Sequence[Bar], period: int = 14) -> list[float | None]:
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
        tr[i] = _true_range(bars[i - 1].close, bars[i].high, bars[i].low)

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


# =============================================================================
# Candidate gate proxies (upper-bound approximations — see module docstring)
# =============================================================================


def _candidate_range_reversion(
    bars: Sequence[Bar],
    *,
    adx_period: int = 14,
    adx_range_max: float = 20.0,  # matches strategy/hl_default_regime_config.py adx_range_max
    range_window: int = 96,
    long_max: float = 0.20,  # matches hl_range_reversion's range_reversion_long_max
    short_min: float = 0.80,  # matches hl_range_reversion's range_reversion_short_min
) -> list[bool]:
    """STRAT-007 gate proxy: RANGE regime + structural extreme (top/bottom 20%).

    Omits the l2_imbalance falling-knife confirmation (needs L2 book history) —
    an upper bound on the real gate-pass rate, per the module docstring.
    """
    n = len(bars)
    adx = _wilder_adx(bars, adx_period)
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    closes = [b.close for b in bars]
    warm = max(adx_period * 2, range_window)
    passed = [False] * n
    for i in range(n):
        if i < warm:
            continue
        a = adx[i]
        if a is None or a >= adx_range_max:
            continue
        window_high = max(highs[i - range_window + 1 : i + 1])
        window_low = min(lows[i - range_window + 1 : i + 1])
        span = window_high - window_low
        if span <= 0:
            continue
        range_pct = (closes[i] - window_low) / span
        passed[i] = range_pct <= long_max or range_pct >= short_min
    return passed


def _candidate_trend_pullback(
    bars: Sequence[Bar],
    *,
    adx_period: int = 14,
    adx_trend_min: float = 25.0,  # matches strategy/hl_default_regime_config.py adx_trend_min
    ema_fast: int = 20,
    ema_slow: int = 50,
    pullback_lookback: int = 5,
) -> list[bool]:
    """STRAT-008 gate proxy: TRENDING regime + pullback-to-fast-EMA + reclaim.

    Requires a pullback THEN a reclaim (not a fresh breakout) — the structural
    anchor that avoids hl_trend_continuation's bought-the-top failure. Omits
    the l2_imbalance direction confirmation (needs L2 book history) — an upper
    bound on the real gate-pass rate, per the module docstring.
    """
    n = len(bars)
    closes = [b.close for b in bars]
    adx = _wilder_adx(bars, adx_period)
    ema_f = _ema(closes, ema_fast)
    ema_s = _ema(closes, ema_slow)
    warm = max(adx_period * 2, ema_slow, pullback_lookback + 1)
    passed = [False] * n
    for i in range(n):
        if i < warm:
            continue
        a = adx[i]
        f = ema_f[i]
        s = ema_s[i]
        if a is None or f is None or s is None or a <= adx_trend_min:
            continue
        window = range(i - pullback_lookback, i)
        if any(ema_f[j] is None for j in window):
            continue
        uptrend = f > s
        downtrend = f < s
        if uptrend:
            pulled_back = any(closes[j] <= ema_f[j] for j in window)  # type: ignore[operator]
            reclaimed = closes[i] > f
            passed[i] = pulled_back and reclaimed
        elif downtrend:
            pulled_back = any(closes[j] >= ema_f[j] for j in window)  # type: ignore[operator]
            reclaimed = closes[i] < f
            passed[i] = pulled_back and reclaimed
    return passed


_CANDIDATES = {
    "range_reversion": _candidate_range_reversion,
    "trend_pullback": _candidate_trend_pullback,
}


# =============================================================================
# CLI
# =============================================================================


def run(
    candidate: str, symbols: list[str], interval: str, start: str, end: str
) -> dict:
    """Fetch real bars per symbol, evaluate the candidate's gate, and summarize."""
    gate_fn = _CANDIDATES[candidate]
    evaluations: list[GateEvaluation] = []
    per_symbol: dict[str, dict] = {}
    min_ts = None
    max_ts = None
    for symbol in symbols:
        bars = load_real_bars(symbol, interval, start, end)
        verdicts = gate_fn(bars)
        sym_evals = [
            GateEvaluation(symbol=symbol, bar_close_ts_ms=b.open_ts_ms, passed=v)
            for b, v in zip(bars, verdicts)
        ]
        evaluations.extend(sym_evals)
        sym_passes = count_gate_passes(sym_evals)
        sym_bars = count_distinct_bars(sym_evals)
        per_symbol[symbol] = {"bars": sym_bars, "gate_passes": sym_passes}
        if bars:
            first, last = bars[0].open_ts_ms, bars[-1].open_ts_ms
            min_ts = first if min_ts is None else min(min_ts, first)
            max_ts = last if max_ts is None else max(max_ts, last)

    total_passes = count_gate_passes(evaluations)
    total_bars = count_distinct_bars(evaluations)
    interval_sec = _INTERVAL_SECONDS.get(interval, 0)
    span_days = (
        days_covered(min_ts, max_ts + interval_sec * 1000)
        if min_ts is not None and max_ts is not None
        else 0.0
    )
    return {
        "candidate": candidate,
        "interval": interval,
        "symbols": symbols,
        "start": start,
        "end": end,
        "days_covered": span_days,
        "distinct_bars_evaluated": total_bars,
        "gate_passes": total_passes,
        "trades_per_day": trades_per_day(total_passes, span_days),
        "per_symbol": per_symbol,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, choices=sorted(_CANDIDATES))
    parser.add_argument("--symbols", nargs="+", required=True)
    parser.add_argument("--interval", required=True, choices=sorted(_INTERVAL_SECONDS))
    parser.add_argument("--start", required=True, help="ISO date, e.g. 2026-06-09")
    parser.add_argument("--end", required=True, help="ISO date, e.g. 2026-07-30")
    args = parser.parse_args(argv)

    result = run(args.candidate, args.symbols, args.interval, args.start, args.end)

    print(f"candidate={result['candidate']} interval={result['interval']} "
          f"symbols={','.join(result['symbols'])} window={result['start']}..{result['end']}")
    print(f"days_covered={result['days_covered']:.2f}")
    for symbol, stats in result["per_symbol"].items():
        print(f"  {symbol}: bars={stats['bars']} gate_passes={stats['gate_passes']}")
    print(f"distinct_bars_evaluated={result['distinct_bars_evaluated']}")
    print(f"gate_passes(combined)={result['gate_passes']}")
    print(f"trades_per_day(combined)={result['trades_per_day']:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
