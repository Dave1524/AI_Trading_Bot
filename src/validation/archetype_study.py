"""Per-archetype / per-regime expectancy study (SPEC-009 S7.2).

Aggregates realized R-multiple records (from the Story 01 trade journal) into
expectancy cells keyed by ``(setup_type, exit_style)`` and, more finely, by
``(setup_type, exit_style, regime)``. Empirical and non-prescriptive: it reports
how stops/targets/trailing/time-exits performed per strategy type so the operator
can see, e.g., trend+trailing vs trend+stop_only. Pure, zero I/O (AC-13) — the
caller maps journal rows to ``ArchetypeTradeRecord`` and applies cost adjustment.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass


@dataclass(frozen=True)
class ArchetypeTradeRecord:
    """One closed trade's R-outcome tagged by archetype + regime. SPEC-009 S2/S7."""

    setup_type: str   # "trend" | "mean_reversion" | "breakout" | "funding_arb"
    exit_style: str   # "stop_only" | "fixed_target" | "trailing" | "time_exit"
    r_multiple: float
    mae_r: float      # maximum adverse excursion in R (<= 0)
    mfe_r: float      # maximum favorable excursion in R (>= 0)
    regime: str       # "TRENDING" | "RANGE" | "VOLATILE"


@dataclass(frozen=True)
class ArchetypeMetrics:
    """Expectancy summary for one archetype cell. SPEC-009 S7.2."""

    n: int
    win_rate: float
    avg_r: float
    median_mfe_r: float
    avg_mae_r: float
    net_ev_r: float   # gross expectancy from realized R (== avg_r); caller nets costs


@dataclass(frozen=True)
class ArchetypeReport:
    by_key: dict[tuple[str, str], ArchetypeMetrics]          # (setup_type, exit_style)
    by_regime: dict[tuple[str, str, str], ArchetypeMetrics]  # (setup_type, exit_style, regime)


class ArchetypeStudy:
    """Group R-multiple records into per-archetype expectancy cells. SPEC-009 S7.2."""

    @staticmethod
    def run(records: list[ArchetypeTradeRecord]) -> ArchetypeReport:
        return ArchetypeReport(
            by_key=_aggregate(records, lambda r: (r.setup_type, r.exit_style)),
            by_regime=_aggregate(records, lambda r: (r.setup_type, r.exit_style, r.regime)),
        )


def _aggregate(records, key_fn) -> dict:
    groups: dict = {}
    for record in records:
        groups.setdefault(key_fn(record), []).append(record)
    return {key: _metrics(group) for key, group in groups.items()}


def _metrics(group: list[ArchetypeTradeRecord]) -> ArchetypeMetrics:
    n = len(group)
    r_values = [g.r_multiple for g in group]
    avg_r = statistics.mean(r_values)
    return ArchetypeMetrics(
        n=n,
        win_rate=sum(1 for r in r_values if r > 0) / n,
        avg_r=avg_r,
        median_mfe_r=statistics.median(g.mfe_r for g in group),
        avg_mae_r=statistics.mean(g.mae_r for g in group),
        net_ev_r=avg_r,
    )
