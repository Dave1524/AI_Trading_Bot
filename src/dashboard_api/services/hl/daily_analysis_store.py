"""Persistence for the HL end-of-day analysis snapshot: Redis + CSV.

Redis holds the full JSON snapshot per Amsterdam day (overwrite-idempotent). The
CSV is a flat one-row-per-day time series for offline analysis; re-running a date
replaces that date's row rather than appending a duplicate, so the timer is safe to
re-fire. Variable-length breakdowns (by symbol / by setup) are encoded as compact
``KEY:net|KEY:net`` strings to keep the CSV schema flat and spreadsheet-friendly.
"""

from __future__ import annotations

import csv
from pathlib import Path

from dashboard_api.models.hl_daily_analysis_models import GroupPnl, HLDailyAnalysisResponse
from redis_layer import keys
from redis_layer.operations import RedisOperations

CSV_FIELDS = [
    "date",
    "generated_at_ms",
    "trades",
    "wins",
    "losses",
    "win_rate",
    "net_pnl_usd",
    "gross_pnl_usd",
    "total_fees_usd",
    "funding_usd",
    "source",
    "r_count",
    "r_avg",
    "r_min",
    "r_max",
    "r_median",
    "sharpe",
    "avg_hold_sec",
    "entry_stops",
    "time_stops",
    "trail_stops",
    "targets",
    "reversals",
    "manual_exits",
    "other_exits",
    "by_symbol",
    "by_setup",
]


def write_redis(ops: RedisOperations, analysis: HLDailyAnalysisResponse) -> None:
    """Store the snapshot JSON at hl:daily_analysis:{date} (overwrite-idempotent)."""
    ops.string_set(keys.hl_daily_analysis(analysis.date), analysis.model_dump_json())


def to_csv_row(analysis: HLDailyAnalysisResponse) -> dict[str, str]:
    """Flatten a snapshot into a single CSV row keyed by CSV_FIELDS."""
    s, r, sb = analysis.summary, analysis.rMultiple, analysis.stopBreakdown
    return {
        "date": analysis.date,
        "generated_at_ms": str(analysis.generatedAtMs),
        "trades": str(s.trades),
        "wins": str(s.wins),
        "losses": str(s.losses),
        "win_rate": f"{s.winRate:.4f}",
        "net_pnl_usd": f"{s.netPnlUsd:.4f}",
        "gross_pnl_usd": f"{s.grossPnlUsd:.4f}",
        "total_fees_usd": f"{s.totalFeesUsd:.4f}",
        "funding_usd": f"{s.fundingUsd:.4f}",
        "source": s.source,
        "r_count": str(r.count),
        "r_avg": f"{r.avg:.4f}",
        "r_min": f"{r.min:.4f}",
        "r_max": f"{r.max:.4f}",
        "r_median": f"{r.median:.4f}",
        "sharpe": f"{analysis.sharpe:.4f}",
        "avg_hold_sec": f"{analysis.avgHoldSec:.2f}",
        "entry_stops": str(sb.entryStop),
        "time_stops": str(sb.timeStop),
        "trail_stops": str(sb.trailStop),
        "targets": str(sb.target),
        "reversals": str(sb.reversal),
        "manual_exits": str(sb.manual),
        "other_exits": str(sb.other),
        "by_symbol": _encode_groups(analysis.bySymbol),
        "by_setup": _encode_groups(analysis.bySetup),
    }


def upsert_csv_row(csv_path: str, analysis: HLDailyAnalysisResponse) -> None:
    """Write the snapshot as the single row for its date, preserving other dates."""
    path = Path(csv_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    by_date = {row["date"]: row for row in _read_existing(path)}
    by_date[analysis.date] = to_csv_row(analysis)
    ordered = [by_date[date] for date in sorted(by_date)]
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(ordered)


def _read_existing(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return [{field: row.get(field, "") for field in CSV_FIELDS} for row in csv.DictReader(handle)]


def _encode_groups(groups: list[GroupPnl]) -> str:
    return "|".join(f"{g.key}:{g.netPnlUsd:.2f}" for g in groups)
