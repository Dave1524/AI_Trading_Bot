#!/usr/bin/env python3
"""Backfill net-of-fee columns on historical LIVE hl_trade_journal rows (A2, story 252).

The rows written before A2 carry NULL ``net_pnl_usd`` / ``net_realized_R`` / ``fee_usd``.
This restates them at the honest owner rate (A1: 2.5 bps fee + 3.5 bps slippage per
leg, both legs) so the allocator / EOD / dashboard have a net series to read, and
stamps ``accounting_source='estimated'`` so a query can always separate estimated
from measured (exchange-sourced) rows.

Size lives on the entry ``hl_fills`` row, not the journal, so this JOINs the two on
``trade_id``. Only ``variant='live'`` rows with a NULL net are touched — shadow_trail
(counterfactual) and already-restated rows are left alone, which makes the script
idempotent. Dry-run by default; pass ``--yes`` to write.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from exits.target_planner import HONEST_SLIPPAGE_BPS_PER_LEG, TAKER_FEE_BPS_PER_LEG
from storage import hl_fills_repo
from storage.database import DatabaseManager

_DEFAULT_DB = os.path.join(os.path.dirname(__file__), "..", "data", "hl_trading.db")


def _estimate_net(row: dict) -> tuple[float, float, float, float | None]:
    """Return (fee_usd, funding_usd, net_pnl_usd, net_realized_R) at the honest rate.

    Funding is 0.0 here — B2 owns historical funding restatement; the column exists
    so that later pass has a home. net_realized_R is None when ``r_unit * size <= 0``
    (mirrors the backtest edge case), leaving net_pnl_usd genuinely set regardless.
    """
    side = str(row["side"]).upper()
    sign = 1.0 if side == "LONG" else -1.0
    entry_px, exit_px = float(row["entry_px"]), float(row["exit_px"])
    size, r_unit = float(row["size"]), float(row["r_unit"])

    gross = (exit_px - entry_px) * size * sign
    notional_both_legs = size * (entry_px + exit_px)
    fee = TAKER_FEE_BPS_PER_LEG / 10_000.0 * notional_both_legs
    slippage = HONEST_SLIPPAGE_BPS_PER_LEG / 10_000.0 * notional_both_legs
    funding = 0.0
    net = gross - fee - slippage + funding

    denom = r_unit * size
    net_R = net / denom if denom > 0 else None
    return fee, funding, net, net_R


def backfill_journal_net(db: DatabaseManager, *, dry_run: bool = True) -> dict:
    """Restate every NULL-net live journal row. Returns {scanned, restated, skipped}."""
    rows = db.execute(
        """
        SELECT j.trade_id AS trade_id, j.side AS side, j.entry_px AS entry_px,
               j.exit_px AS exit_px, j.r_unit AS r_unit, f.size AS size
        FROM hl_trade_journal j
        JOIN hl_fills f ON f.trade_id = j.trade_id
        WHERE j.variant = 'live' AND j.net_pnl_usd IS NULL
        """
    ).fetchall()

    scanned = len(rows)
    restated = 0
    for row in rows:
        fee, funding, net, net_R = _estimate_net(dict(row))
        if dry_run:
            continue
        db.execute(
            """
            UPDATE hl_trade_journal
            SET fee_usd = ?, funding_usd = ?, net_pnl_usd = ?, net_realized_R = ?,
                accounting_source = 'estimated'
            WHERE trade_id = ? AND variant = 'live'
            """,
            (fee, funding, net, net_R, row["trade_id"]),
        )
        restated += 1

    if not dry_run:
        db.commit()
    return {"scanned": scanned, "restated": restated, "skipped": scanned - restated}


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill net columns on hl_trade_journal.")
    parser.add_argument("--db", default=_DEFAULT_DB, help="SQLite path (default: canonical DB)")
    parser.add_argument("--yes", action="store_true", help="write changes (default: dry-run)")
    args = parser.parse_args()

    db = DatabaseManager(args.db)
    db.initialize()
    hl_fills_repo.initialize(db)  # ensure the A2 net columns exist before an UPDATE
    result = backfill_journal_net(db, dry_run=not args.yes)
    mode = "WROTE" if args.yes else "DRY-RUN (no writes; pass --yes to apply)"
    print(
        f"[backfill_hl_journal_net] {mode} — scanned={result['scanned']} "
        f"restated={result['restated']} skipped={result['skipped']}"
    )
    db.close()


if __name__ == "__main__":
    main()
