"""Unit tests for scripts/estimate_setup_frequency.py — the C3 frequency estimator.

Design story (C3): this test makes the *counting logic* trustworthy, not the
design. It exercises three pure functions with a synthetic bar series — no
network, no real HL data, no strategy gate logic under test here.

Snag #47 trap: an evaluation source (live tick flood, retried page fetch, WS
snapshot re-send) can re-deliver the SAME closed bar multiple times. Naive
counting over the raw stream inflates gate-pass frequency by however many times
a bar is re-seen (observed ~60x when 1m ticks were mis-treated as 60 distinct
1h evaluations). `dedupe_bar_evaluations` / `count_gate_passes` must collapse
to one verdict per (symbol, bar_close_ts_ms) regardless of how many times that
bar was delivered.
"""

from __future__ import annotations

import os
import sys

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _REPO_ROOT)

from scripts.estimate_setup_frequency import (  # noqa: E402
    GateEvaluation,
    count_distinct_bars,
    count_gate_passes,
    days_covered,
    dedupe_bar_evaluations,
    trades_per_day,
)


def _ev(symbol: str, ts_ms: int, passed: bool) -> GateEvaluation:
    return GateEvaluation(symbol=symbol, bar_close_ts_ms=ts_ms, passed=passed)


# ---------------------------------------------------------------------------
# N gate passes over a D-day synthetic series -> N/D trades/day
# ---------------------------------------------------------------------------


def test_trades_per_day_divides_gate_passes_by_days():
    assert trades_per_day(gate_passes=10, days=2.0) == 5.0


def test_trades_per_day_combined_with_days_covered_from_real_span():
    # 5 distinct daily bars, one gate pass every other bar (2 passes), spanning
    # exactly 4 days (5 bars * 1 day apart, first-to-last span).
    one_day_ms = 86_400_000
    start = 1_700_000_000_000
    evals = [
        _ev("BTC", start + i * one_day_ms, passed=(i % 2 == 0)) for i in range(5)
    ]
    passes = count_gate_passes(evals)
    assert passes == 3  # i = 0, 2, 4
    d = days_covered(start, start + 4 * one_day_ms)
    assert d == 4.0
    assert trades_per_day(passes, d) == 0.75


# ---------------------------------------------------------------------------
# zero-bar and single-day inputs do not divide by zero
# ---------------------------------------------------------------------------


def test_trades_per_day_zero_days_returns_zero_not_raise():
    assert trades_per_day(gate_passes=0, days=0.0) == 0.0
    assert trades_per_day(gate_passes=7, days=0.0) == 0.0


def test_days_covered_equal_or_inverted_bounds_returns_zero_not_raise():
    assert days_covered(start_ts_ms=1_000, end_ts_ms=1_000) == 0.0
    assert days_covered(start_ts_ms=2_000, end_ts_ms=1_000) == 0.0


def test_trades_per_day_single_day_input_no_divide_by_zero():
    d = days_covered(start_ts_ms=0, end_ts_ms=86_400_000)
    assert d == 1.0
    assert trades_per_day(gate_passes=3, days=d) == 3.0


def test_count_gate_passes_empty_input_is_zero():
    assert count_gate_passes([]) == 0
    assert count_distinct_bars([]) == 0


# ---------------------------------------------------------------------------
# distinct bar-close evaluations, not tick re-deliveries (Snag #47)
# ---------------------------------------------------------------------------


def test_dedupe_collapses_repeated_bar_close_to_one_verdict():
    # The SAME bar (symbol, ts) delivered 60x (a 1m tick flood mis-fed as 60
    # separate 1h evaluations) must collapse to exactly one verdict.
    ts = 1_700_000_000_000
    evals = [_ev("BTC", ts, passed=True) for _ in range(60)]
    deduped = dedupe_bar_evaluations(evals)
    assert len(deduped) == 1
    assert count_gate_passes(evals) == 1
    assert count_distinct_bars(evals) == 1


def test_dedupe_keeps_bars_separate_across_symbols_and_timestamps():
    ts0 = 1_700_000_000_000
    ts1 = ts0 + 3_600_000
    evals = [
        _ev("BTC", ts0, passed=True),
        _ev("BTC", ts0, passed=True),  # re-delivery of the same BTC bar
        _ev("BTC", ts1, passed=False),  # a different BTC bar
        _ev("ETH", ts0, passed=True),  # same ts, different symbol -> distinct
    ]
    assert count_distinct_bars(evals) == 3
    assert count_gate_passes(evals) == 2  # BTC@ts0 pass, ETH@ts0 pass; BTC@ts1 fail


def test_redelivery_does_not_inflate_frequency_estimate():
    # Without dedupe this would read 60 trades/day instead of 1: the exact
    # ~60x inflation the Snag #47 trap describes for a 1m-tick-fed 1h gate.
    one_day_ms = 86_400_000
    start = 0
    end = one_day_ms
    ts_in_window = 43_200_000  # noon of day 0 — one real bar close
    flooded = [_ev("BTC", ts_in_window, passed=True) for _ in range(60)]
    passes = count_gate_passes(flooded)
    d = days_covered(start, end)
    assert trades_per_day(passes, d) == 1.0
