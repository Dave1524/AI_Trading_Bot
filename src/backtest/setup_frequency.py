"""Pure setup-frequency counting primitives — C3 (Net-Edge Reset, story 259).

Offline analysis only: no I/O, no venue, no config. Counts how often a
candidate's entry gate is satisfied at bar close and turns that into trades/day.

Lives in ``src/backtest/`` rather than ``src/research/`` because a top-level
script imports it, and ``tests/unit/test_hl_research_isolation.py`` treats all of
``scripts/`` as live code that may never import ``research`` (RESEARCH-001 §9).

Extracted from ``scripts/estimate_setup_frequency.py`` so the counting arithmetic —
the part that makes the published frequency number trustworthy, and the only part
with unit tests — is a separately readable unit rather than a section header inside
a 400-line CLI script. The script keeps the I/O, the gate proxies, and argument
parsing; this module owns the arithmetic.

Snag #47 trap (sub-interval tick re-delivery inflates frequency ~60x): every
counting path funnels through ``dedupe_bar_evaluations``, which collapses to ONE
verdict per ``(symbol, bar_close_ts_ms)`` no matter how many times that bar was
delivered. Pinned by ``tests/unit/test_estimate_setup_frequency.py``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

_MS_PER_DAY = 86_400_000.0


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
