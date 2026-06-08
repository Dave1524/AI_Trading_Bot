"""Trade-journal CRUD over the hl_trade_journal table (mirrors hl_fills_repo style).

Persists `ClosedTrade` records and computes per-setup / per-regime R-expectancy.
All functions are fail-safe at the boundary: callers wrap them in try/except if
they need to tolerate DB errors without crashing (e.g. the executor cycle).
SPEC-009 S2, S7.
"""

from __future__ import annotations

import time

from exits.trade_journal import ClosedTrade
from storage.database import DatabaseManager


def insert_journal_entry(db: DatabaseManager, trade: ClosedTrade) -> None:
    """INSERT OR IGNORE a closed trade into hl_trade_journal. Does NOT commit."""
    db.execute(
        """
        INSERT OR IGNORE INTO hl_trade_journal
            (trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms,
             time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R, mae_R, mfe_R,
             exit_reason, regime, setup_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trade.trade_id,
            trade.symbol,
            trade.side,
            trade.entry_px,
            trade.exit_px,
            trade.entry_ts_ms,
            trade.exit_ts_ms,
            trade.time_in_trade_sec,
            trade.capital_usd,
            trade.risk_pct,
            trade.r_unit,
            trade.realized_R,
            trade.mae_R,
            trade.mfe_R,
            trade.exit_reason,
            trade.regime,
            trade.setup_id,
            time.time(),
        ),
    )


def get_expectancy_by_setup(
    db: DatabaseManager,
    since_ts: int | None = None,
) -> list[dict]:
    """Per-setup expectancy: count, avg realized/MAE/MFE in R, and win rate."""
    where = "WHERE exit_ts_ms >= ?" if since_ts is not None else ""
    params: tuple = (since_ts,) if since_ts is not None else ()
    cursor = db.execute(
        f"""
        SELECT setup_id,
               COUNT(*) AS count,
               AVG(realized_R) AS avg_realized_R,
               AVG(mae_R) AS avg_mae_R,
               AVG(mfe_R) AS avg_mfe_R,
               SUM(CASE WHEN realized_R > 0 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS win_rate
        FROM hl_trade_journal
        {where}
        GROUP BY setup_id
        """,
        params,
    )
    return [dict(row) for row in cursor.fetchall()]


def get_expectancy_by_regime(
    db: DatabaseManager,
    since_ts: int | None = None,
) -> list[dict]:
    """Per-regime expectancy: count, avg realized/MAE/MFE in R."""
    where = "WHERE exit_ts_ms >= ?" if since_ts is not None else ""
    params: tuple = (since_ts,) if since_ts is not None else ()
    cursor = db.execute(
        f"""
        SELECT regime,
               COUNT(*) AS count,
               AVG(realized_R) AS avg_realized_R,
               AVG(mae_R) AS avg_mae_R,
               AVG(mfe_R) AS avg_mfe_R
        FROM hl_trade_journal
        {where}
        GROUP BY regime
        """,
        params,
    )
    return [dict(row) for row in cursor.fetchall()]


def get_journal_entries(
    db: DatabaseManager,
    since_ts: int | None = None,
    limit: int = 200,
) -> list[dict]:
    """Most-recent closed trades first; optional WHERE exit_ts_ms >= since_ts."""
    if since_ts is not None:
        cursor = db.execute(
            "SELECT * FROM hl_trade_journal WHERE exit_ts_ms >= ? ORDER BY exit_ts_ms DESC LIMIT ?",
            (since_ts, limit),
        )
    else:
        cursor = db.execute(
            "SELECT * FROM hl_trade_journal ORDER BY exit_ts_ms DESC LIMIT ?",
            (limit,),
        )
    return [dict(row) for row in cursor.fetchall()]
