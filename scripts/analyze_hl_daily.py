"""End-of-day HL trade-analysis job (run by the systemd daily timer).

Computes the Europe/Amsterdam-day analysis, writes the JSON snapshot to Redis
(hl:daily_analysis:{date}) and upserts a flat one-row-per-day record into
data/daily_analysis.csv.

Process-isolated from the trading engine: any failure exits non-zero and is logged
by systemd without ever touching the bot. A quiet day (no trades) writes an
all-zero snapshot rather than failing — the success criterion is "a snapshot for
every day", including the days nothing traded.

Usage:
    python scripts/analyze_hl_daily.py                  # today (Europe/Amsterdam)
    python scripts/analyze_hl_daily.py --date 2026-06-12
    python scripts/analyze_hl_daily.py --csv data/daily_analysis.csv
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import date as Date

from config.loader import load_config
from dashboard_api.models.hl_daily_analysis_models import HLDailyAnalysisResponse
from dashboard_api.services.hl import daily_analysis, daily_analysis_store
from dashboard_api.services.hl.performance import parse_date
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage import hl_fills_repo
from storage.database import DatabaseManager

DEFAULT_CSV = "data/daily_analysis.csv"


def _hl_sqlite_path() -> str:
    """Match run_hl.py so the job reads exactly the DB the executor writes."""
    return os.environ.get("HL_SQLITE_PATH", "data/hl_trading.db")


def run(
    ops: RedisOperations,
    db: DatabaseManager,
    day: Date,
    csv_path: str,
    *,
    now_ms: int,
) -> HLDailyAnalysisResponse:
    """Compute + persist (Redis snapshot + CSV row) one day's analysis."""
    analysis = daily_analysis.compute_daily_analysis(ops, db, day, generated_at_ms=now_ms)
    daily_analysis_store.write_redis(ops, analysis)
    daily_analysis_store.upsert_csv_row(csv_path, analysis)
    return analysis


def _connect_ops() -> RedisOperations:
    client = RedisClient(load_config().redis)
    client.connect()
    return RedisOperations(client)


def _format_summary(a: HLDailyAnalysisResponse) -> str:
    s, r, sb = a.summary, a.rMultiple, a.stopBreakdown
    return (
        f"HL daily analysis {a.date} ({a.timezone})\n"
        f"  trades={s.trades} win_rate={s.winRate:.0%} net=${s.netPnlUsd:.2f} "
        f"gross=${s.grossPnlUsd:.2f} fees=${s.totalFeesUsd:.2f} source={s.source}\n"
        f"  R: n={r.count} avg={r.avg:+.3f} med={r.median:+.3f} "
        f"min={r.min:+.3f} max={r.max:+.3f} sharpe={a.sharpe:.3f}\n"
        f"  avg_hold={a.avgHoldSec:.0f}s  stops: entry={sb.entryStop} time={sb.timeStop} "
        f"trail={sb.trailStop} target={sb.target} reversal={sb.reversal} manual={sb.manual}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="HL end-of-day trade analysis")
    parser.add_argument("--date", default=None, help="Amsterdam day YYYY-MM-DD (default: today)")
    parser.add_argument("--csv", default=DEFAULT_CSV, help=f"CSV path (default: {DEFAULT_CSV})")
    parser.add_argument("--db", default=_hl_sqlite_path(), help="HL SQLite path")
    args = parser.parse_args()

    try:
        ops = _connect_ops()
        db = DatabaseManager(args.db)
        hl_fills_repo.initialize(db)
        analysis = run(ops, db, parse_date(args.date), args.csv, now_ms=int(time.time() * 1000))
    except Exception as exc:  # sidecar job — log and exit, never propagate to the engine
        print(f"ERROR: HL daily analysis failed: {exc}", file=sys.stderr)
        return 1

    print(_format_summary(analysis))
    print(f"  -> redis hl:daily_analysis:{analysis.date}   csv {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
