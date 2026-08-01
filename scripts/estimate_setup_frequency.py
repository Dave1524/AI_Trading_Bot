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
from collections.abc import Sequence

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from backtest.hl_source import HLCandleSource  # noqa: E402
from backtest.bar_indicators import Bar, ema, true_range, wilder_adx  # noqa: E402
from backtest.setup_frequency import (  # noqa: E402
    GateEvaluation,
    count_distinct_bars,
    count_gate_passes,
    days_covered,
    dedupe_bar_evaluations,
    trades_per_day,
)

_INTERVAL_SECONDS: dict[str, int] = {
    "15m": 900,
    "1h": 3_600,
}


# =============================================================================
# Real-bar loading (via backtest.hl_source.HLCandleSource — real HL bars only)
# =============================================================================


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
    adx = wilder_adx(bars, adx_period)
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
    adx = wilder_adx(bars, adx_period)
    ema_f = ema(closes, ema_fast)
    ema_s = ema(closes, ema_slow)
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
