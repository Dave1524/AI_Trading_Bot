#!/usr/bin/env python3
"""Reset Hyperliquid paper trading UI state (trade log, positions, metrics).

Clears:
  - Redis: every hl:trade_log:* hash
  - Redis: hl:executor:positions ({}), hl:executor:realized_pnl (0)
  - Redis: hl:monitoring:metrics, hl:circuit_breaker:state (fresh counters / CB)
  - SQLite: all rows in hl_fills AND hl_trade_journal (default DB: data/hl_trading.db)
    — clearing both keeps attribution clean; the journal previously survived a
    reset and could re-contaminate per-setup stats (DOC-010 #43).

After running, restart the HL executor (or full stack) so in-memory open positions
are not re-published from a still-running process.

Usage (from project root):
  python scripts/clean_hl_paper_state.py              # dry-run
  python scripts/clean_hl_paper_state.py --yes
  python scripts/clean_hl_paper_state.py --yes --redis-only
  python scripts/clean_hl_paper_state.py --yes --sqlite-only --db-path data/hl_trading.db
"""

from __future__ import annotations

import argparse
import sys

sys.path.insert(0, "src")

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_circuit_breaker_state,
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_monitoring_metrics,
)
from redis_layer.operations import RedisOperations
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager

TRADE_LOG_PATTERN = "hl:trade_log:*"
DEFAULT_HL_DB = "data/hl_trading.db"


def _clean_redis(ops: RedisOperations, r, dry_run: bool) -> dict[str, int]:
    counts: dict[str, int] = {"hl:trade_log:*": 0}
    keys = list(r.scan_iter(match=TRADE_LOG_PATTERN, count=500))
    counts["hl:trade_log:*"] = len(keys)

    extra_keys = [
        hl_monitoring_metrics(),
        hl_circuit_breaker_state(),
    ]

    if dry_run:
        return counts

    for key in keys:
        ops.delete(key)

    ops.string_set(hl_executor_positions(), "{}")
    ops.string_set(hl_executor_realized_pnl(), "0.0")

    for k in extra_keys:
        if r.exists(k):
            ops.delete(k)

    return counts


def _count_rows(db: DatabaseManager, table: str) -> int:
    cur = db.execute(f"SELECT COUNT(*) AS c FROM {table}")
    row = cur.fetchone()
    return int(row["c"]) if row else 0


def _clean_sqlite(db_path: str, dry_run: bool) -> dict[str, int]:
    """Count (dry-run) or clear hl_fills + hl_trade_journal; per-table rowcounts."""
    db = DatabaseManager(db_path)
    hl_fills_repo.initialize(db)  # provisions hl_fills AND hl_trade_journal
    if dry_run:
        return {
            "hl_fills": _count_rows(db, "hl_fills"),
            "hl_trade_journal": _count_rows(db, "hl_trade_journal"),
        }
    return {
        "hl_fills": hl_fills_repo.clear_all_hl_fills(db),
        "hl_trade_journal": journal_repo.clear_all_hl_journal(db),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Clear HL paper trade log, positions, and SQLite hl_fills"
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Actually delete data (default: dry-run summary only)",
    )
    parser.add_argument(
        "--redis-only",
        action="store_true",
        help="Skip SQLite hl_fills",
    )
    parser.add_argument(
        "--sqlite-only",
        action="store_true",
        help="Skip Redis HL executor / trade log keys",
    )
    parser.add_argument(
        "--db-path",
        default=DEFAULT_HL_DB,
        help=f"Path to HL SQLite DB (default: {DEFAULT_HL_DB})",
    )
    args = parser.parse_args()

    dry_run = not args.yes

    if args.redis_only and args.sqlite_only:
        print("Nothing to do: both --redis-only and --sqlite-only set.")
        sys.exit(1)

    if not args.sqlite_only:
        config = load_config()
        client = RedisClient(config.redis)
        client.connect()
        ops = RedisOperations(client)
        r = client.client
        try:
            counts = _clean_redis(ops, r, dry_run=dry_run)
            n_logs = counts["hl:trade_log:*"]
            if dry_run:
                print(
                    f"[dry-run] Would delete {n_logs} hl:trade_log:* key(s); "
                    "reset hl:executor:positions, hl:executor:realized_pnl, "
                    "hl:monitoring:metrics, hl:circuit_breaker:state."
                )
            else:
                print(
                    f"Deleted {n_logs} hl:trade_log:* key(s); "
                    "reset positions, realized PnL, monitoring metrics, circuit breaker state."
                )
        finally:
            client.disconnect()

    if not args.redis_only:
        counts = _clean_sqlite(args.db_path, dry_run=dry_run)
        verb = "Would DELETE" if dry_run else "Deleted"
        prefix = "[dry-run] " if dry_run else ""
        print(
            f"{prefix}{verb} {counts['hl_fills']} hl_fills + "
            f"{counts['hl_trade_journal']} hl_trade_journal row(s) ({args.db_path})."
        )

    if dry_run:
        print("Run with --yes to apply. Restart HL executor after clearing Redis.")


if __name__ == "__main__":
    main()
