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

# A reversal_signal close held below the executor's min-hold floor is whipsaw
# churn — the same position torn down and rebuilt each ~1 s cycle, banking ~0 R
# while paying slippage. Post-fix the executor cannot emit one (same-side dedup +
# min_hold gate, fix-hl-mean-reversion-churn.md), so any sub-floor reversal is
# pre-fix noise that buries genuine edge. Attribution callers pass min_hold_sec
# to exclude it; get_journal_entries stays unfiltered as the raw audit trail.
# Mirrors the executor's min_hold_sec knob. See DOC-010 #43.
_CHURN_EXIT_REASON = "reversal_signal"
DEFAULT_CHURN_MIN_HOLD_SEC = 30.0


def _attribution_where(
    since_ts: int | None,
    min_hold_sec: float | None,
) -> tuple[str, tuple]:
    """Compose the optional WHERE clause shared by the expectancy queries."""
    clauses: list[str] = []
    params: list[object] = []
    if since_ts is not None:
        clauses.append("exit_ts_ms >= ?")
        params.append(since_ts)
    if min_hold_sec is not None:
        clauses.append("NOT (exit_reason = ? AND time_in_trade_sec < ?)")
        params += [_CHURN_EXIT_REASON, min_hold_sec]
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, tuple(params)


def insert_journal_entry(db: DatabaseManager, trade: ClosedTrade) -> None:
    """INSERT OR IGNORE a closed trade into hl_trade_journal. Does NOT commit.

    The UNIQUE(trade_id, variant) constraint makes this idempotent: re-inserting
    the same (trade_id, variant) pair is silently ignored.
    """
    db.execute(
        """
        INSERT OR IGNORE INTO hl_trade_journal
            (trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms,
             time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R, mae_R, mfe_R,
             exit_reason, regime, setup_id, variant, n_exits, intervened, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            trade.variant,
            trade.n_exits,
            1 if trade.intervened else 0,
            time.time(),
        ),
    )


def get_expectancy_by_setup(
    db: DatabaseManager,
    since_ts: int | None = None,
    min_hold_sec: float | None = None,
) -> list[dict]:
    """Per-setup expectancy: count, avg realized/MAE/MFE in R, and win rate.

    min_hold_sec (e.g. DEFAULT_CHURN_MIN_HOLD_SEC) excludes sub-floor
    reversal_signal churn — see _attribution_where.
    """
    where, params = _attribution_where(since_ts, min_hold_sec)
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
    min_hold_sec: float | None = None,
) -> list[dict]:
    """Per-regime expectancy: count, avg realized/MAE/MFE in R.

    min_hold_sec excludes sub-floor reversal_signal churn — see
    _attribution_where.
    """
    where, params = _attribution_where(since_ts, min_hold_sec)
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


def clear_all_hl_journal(db: DatabaseManager) -> int:
    """DELETE all rows from hl_trade_journal. Safe if empty. Returns rowcount.

    Commits (mirrors hl_fills_repo.clear_all_hl_fills) so a paper reset leaves a
    clean attribution slate — fills and journal are cleared together.
    """
    cur = db.execute("DELETE FROM hl_trade_journal")
    db.commit()
    return int(cur.rowcount or 0)
