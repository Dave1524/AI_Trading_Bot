"""HL fills CRUD repository — wraps DatabaseManager for the hl_fills table.

All functions are fail-safe: callers must wrap them in try/except if they need
to tolerate DB errors without crashing (e.g. OMS._write_trade_log).
"""

from __future__ import annotations

import logging
import time

from storage.database import DatabaseManager
from storage.schema import (
    HL_FILLS_INDEXES,
    HL_FILLS_MIGRATIONS,
    HL_FILLS_TABLE,
    HL_JOURNAL_MIGRATIONS,
    HL_TRADE_JOURNAL_INDEXES,
    HL_TRADE_JOURNAL_TABLE,
)

logger = logging.getLogger(__name__)


def initialize(db: DatabaseManager) -> None:
    """Create the HL persistence tables idempotently; safe to call on every startup.

    Order is load-bearing: indexes run last so one may target a migration-only column.
    On a pre-existing DB the CREATE TABLE is a no-op, so such a column exists only once
    its migration has run.  Mirrors DatabaseManager.initialize.
    """
    db.execute(HL_FILLS_TABLE)
    _run_hl_fills_migrations(db)
    for idx in HL_FILLS_INDEXES:
        db.execute(idx)
    db.commit()
    initialize_journal(db)


def initialize_journal(db: DatabaseManager) -> None:
    """Create hl_trade_journal idempotently; rebuilds, migrates, indexes; commits.

    The rebuild must precede the migrations: it detects the legacy schema by the absence
    of ``variant``, which HL_JOURNAL_MIGRATIONS itself adds — migrating first would
    strand the table on the legacy UNIQUE(trade_id).  Indexes run last, per ``initialize``.
    """
    db.execute(HL_TRADE_JOURNAL_TABLE)
    _rebuild_hl_journal_if_needed(db)
    _run_hl_journal_migrations(db)
    for idx in HL_TRADE_JOURNAL_INDEXES:
        db.execute(idx)
    db.commit()


def _rebuild_hl_journal_if_needed(db: DatabaseManager) -> None:
    """Rebuild hl_trade_journal when it still has the legacy UNIQUE(trade_id) constraint.

    The shadow A/B feature needs UNIQUE(trade_id, variant) to store both a live
    and a shadow row per trade.  SQLite does not support ALTER TABLE to change
    a column-level UNIQUE constraint, so the table is rebuilt here.  Pre-existing
    live rows are preserved with variant='live', n_exits=1, intervened=0.
    """
    cursor = db.execute("PRAGMA table_info(hl_trade_journal)")
    cols = {row[1] for row in cursor.fetchall()}
    if not cols:
        return  # table not yet created — DDL will create it with the new schema
    if "variant" in cols:
        return  # already has the new schema
    logger.info("Migration: rebuilding hl_trade_journal with UNIQUE(trade_id, variant)")
    db.execute(HL_TRADE_JOURNAL_TABLE.replace("hl_trade_journal", "hl_trade_journal_rebuild"))
    db.execute(
        """
        INSERT INTO hl_trade_journal_rebuild
            (trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms,
             time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R,
             mae_R, mfe_R, exit_reason, regime, setup_id,
             variant, n_exits, intervened, created_at)
        SELECT trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms,
               time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R,
               mae_R, mfe_R, exit_reason, regime, setup_id,
               'live', 1, 0, created_at
        FROM hl_trade_journal
        """
    )
    db.execute("DROP TABLE hl_trade_journal")
    db.execute("ALTER TABLE hl_trade_journal_rebuild RENAME TO hl_trade_journal")


def _run_hl_fills_migrations(db: DatabaseManager) -> None:
    """Add pre-trade columns to existing hl_fills tables if missing."""
    cursor = db.execute("PRAGMA table_info(hl_fills)")
    existing = {row[1] for row in cursor.fetchall()}
    for col_name, alter_sql in HL_FILLS_MIGRATIONS:
        if col_name not in existing:
            db.execute(alter_sql)
            logger.info("Migration: added column '%s' to hl_fills table", col_name)


def _run_hl_journal_migrations(db: DatabaseManager) -> None:
    """Add newly-introduced journal columns to existing hl_trade_journal tables if missing."""
    cursor = db.execute("PRAGMA table_info(hl_trade_journal)")
    existing = {row[1] for row in cursor.fetchall()}
    for col_name, alter_sql in HL_JOURNAL_MIGRATIONS:
        if col_name not in existing:
            db.execute(alter_sql)
            logger.info("Migration: added column '%s' to hl_trade_journal table", col_name)


def _opt_float(value: object) -> float | None:
    """Parse an optional numeric trade-log field; None when absent/blank/invalid."""
    if value in (None, ""):
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def insert_hl_fill(db: DatabaseManager, fill_dict: dict) -> None:
    """INSERT OR IGNORE a fill into hl_fills.

    Does NOT call db.commit() — caller is responsible.

    fill_dict keys (matching OMS hl:trade_log hash fields):
        trade_id, symbol, side, size, fill_px, slippage_bps, setup_id,
        confidence, exchange_ts, filled_ts (→ ts as unix ms), capital_usd
        Optional: pre_trade_context (JSON str), pre_trade_score, pre_trade_blocked, pre_trade_block_reason
    """
    filled_ts_raw = float(fill_dict.get("filled_ts", 0))
    # filled_ts from OMS is unix seconds (float); convert to integer milliseconds
    ts = int(filled_ts_raw * 1000) if filled_ts_raw < 1e12 else int(filled_ts_raw)

    pre_trade_context = fill_dict.get("pre_trade_context")
    pre_trade_score = fill_dict.get("pre_trade_score")
    pre_trade_blocked = 1 if fill_dict.get("pre_trade_blocked") in (True, "1", 1) else 0
    pre_trade_block_reason = fill_dict.get("pre_trade_block_reason") or None

    # SPEC-009 Story 06 — protective stop/target + lifecycle columns (all optional;
    # absent on a plain pre-Story-06 fill_dict, which inserts NULL).
    stop_order_id = fill_dict.get("stop_order_id") or None
    tp_order_id = fill_dict.get("tp_order_id") or None
    lifecycle_state = fill_dict.get("lifecycle_state") or None
    flatten_reason = fill_dict.get("flatten_reason") or None
    crossed = fill_dict.get("crossed")
    if crossed in (True, "1", 1, "true", "True"):
        crossed_i: int | None = 1
    elif crossed in (False, "0", 0, "false", "False"):
        crossed_i = 0
    else:
        crossed_i = None

    db.execute(
        """
        INSERT OR IGNORE INTO hl_fills
            (trade_id, ts, symbol, side, size, fill_px, slippage_bps,
             setup_id, confidence, exchange_ts, capital_usd, pnl_usd, created_at,
             pre_trade_context, pre_trade_score, pre_trade_blocked, pre_trade_block_reason,
             stop_loss_px, target_px, stop_order_id, tp_order_id, lifecycle_state,
             stop_verified_ts, flatten_reason, gross_pnl_usd, fee_usd, builder_fee_usd,
             funding_usd, net_pnl_usd, accounting_source, fee_token, exchange_tid,
             exchange_oid, exchange_hash, crossed, liquidity_role, raw_payload_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fill_dict["trade_id"],
            ts,
            fill_dict["symbol"],
            fill_dict["side"],
            float(fill_dict["size"]),
            float(fill_dict["fill_px"]),
            float(fill_dict.get("slippage_bps", 0.0)),
            fill_dict["setup_id"],
            float(fill_dict["confidence"]),
            int(float(fill_dict["exchange_ts"])),
            float(fill_dict["capital_usd"]),
            _opt_float(fill_dict.get("pnl_usd")),
            time.time(),
            pre_trade_context,
            float(pre_trade_score) if pre_trade_score is not None else None,
            pre_trade_blocked,
            pre_trade_block_reason,
            _opt_float(fill_dict.get("stop_loss_px")),
            _opt_float(fill_dict.get("target_px")),
            stop_order_id,
            tp_order_id,
            lifecycle_state,
            _opt_float(fill_dict.get("stop_verified_ts")),
            flatten_reason,
            _opt_float(fill_dict.get("gross_pnl_usd")),
            _opt_float(fill_dict.get("fee_usd")),
            _opt_float(fill_dict.get("builder_fee_usd")),
            _opt_float(fill_dict.get("funding_usd")),
            _opt_float(fill_dict.get("net_pnl_usd")),
            fill_dict.get("accounting_source") or None,
            fill_dict.get("fee_token") or None,
            fill_dict.get("exchange_tid") or None,
            fill_dict.get("exchange_oid") or None,
            fill_dict.get("exchange_hash") or None,
            crossed_i,
            fill_dict.get("liquidity_role") or None,
            fill_dict.get("raw_payload_json") or None,
        ),
    )


def update_hl_fill_accounting(db: DatabaseManager, trade_id: str, fields: dict) -> None:
    """Merge terminal accounting fields onto an existing fill row."""
    db.execute(
        """
        UPDATE hl_fills
        SET gross_pnl_usd = ?,
            fee_usd = ?,
            builder_fee_usd = ?,
            funding_usd = ?,
            net_pnl_usd = ?,
            accounting_source = ?,
            fee_token = ?,
            exchange_tid = ?,
            exchange_oid = ?,
            exchange_hash = ?,
            crossed = ?,
            liquidity_role = ?,
            raw_payload_json = ?,
            pnl_usd = ?
        WHERE trade_id = ?
        """,
        (
            _opt_float(fields.get("gross_pnl_usd")),
            _opt_float(fields.get("fee_usd")),
            _opt_float(fields.get("builder_fee_usd")),
            _opt_float(fields.get("funding_usd")),
            _opt_float(fields.get("net_pnl_usd")),
            fields.get("accounting_source") or None,
            fields.get("fee_token") or None,
            fields.get("exchange_tid") or None,
            fields.get("exchange_oid") or None,
            fields.get("exchange_hash") or None,
            1 if fields.get("crossed") in (True, "1", 1, "true", "True") else (
                0 if fields.get("crossed") in (False, "0", 0, "false", "False") else None
            ),
            fields.get("liquidity_role") or None,
            fields.get("raw_payload_json") or None,
            _opt_float(fields.get("net_pnl_usd")),
            trade_id,
        ),
    )


def get_hl_fills(
    db: DatabaseManager,
    since_ts: int | None = None,
    limit: int = 100,
) -> list[dict]:
    """SELECT fills ORDER BY ts DESC; optional WHERE ts >= since_ts."""
    if since_ts is not None:
        cursor = db.execute(
            "SELECT * FROM hl_fills WHERE ts >= ? ORDER BY ts DESC LIMIT ?",
            (since_ts, limit),
        )
    else:
        cursor = db.execute(
            "SELECT * FROM hl_fills ORDER BY ts DESC LIMIT ?",
            (limit,),
        )
    return [dict(row) for row in cursor.fetchall()]


def get_hl_fills_by_symbol(
    db: DatabaseManager,
    since_ts: int | None = None,
) -> list[dict]:
    """Aggregate fills grouped by symbol with optional since_ts filter."""
    _where = "WHERE ts >= ?" if since_ts is not None else ""
    _params: tuple = (since_ts,) if since_ts is not None else ()
    cursor = db.execute(
        f"""
        SELECT symbol,
               COUNT(*) AS fills,
               AVG(slippage_bps) AS avg_slip,
               SUM(pnl_usd) AS pnl
        FROM hl_fills
        {_where}
        GROUP BY symbol
        """,
        _params,
    )
    return [dict(row) for row in cursor.fetchall()]


def get_hl_fills_by_setup(
    db: DatabaseManager,
    since_ts: int | None = None,
) -> list[dict]:
    """Aggregate fills grouped by setup_id with optional since_ts filter."""
    _where = "WHERE ts >= ?" if since_ts is not None else ""
    _params: tuple = (since_ts,) if since_ts is not None else ()
    cursor = db.execute(
        f"""
        SELECT setup_id,
               COUNT(*) AS fills,
               AVG(slippage_bps) AS avg_slip,
               SUM(pnl_usd) AS pnl
        FROM hl_fills
        {_where}
        GROUP BY setup_id
        """,
        _params,
    )
    return [dict(row) for row in cursor.fetchall()]


def get_hl_performance_summary(
    db: DatabaseManager,
    since_ts: int | None = None,
) -> dict:
    """Return {total_fills, avg_slippage_bps, total_pnl_usd, by_symbol, by_setup}."""
    _where = "WHERE ts >= ?" if since_ts is not None else ""
    _params: tuple = (since_ts,) if since_ts is not None else ()
    cursor = db.execute(
        f"""
        SELECT COUNT(*) AS total_fills,
               AVG(slippage_bps) AS avg_slippage_bps,
               SUM(pnl_usd) AS total_pnl_usd
        FROM hl_fills
        {_where}
        """,
        _params,
    )
    row = dict(cursor.fetchone() or {})
    return {
        "total_fills": row.get("total_fills") or 0,
        "avg_slippage_bps": row.get("avg_slippage_bps"),
        "total_pnl_usd": row.get("total_pnl_usd"),
        "by_symbol": get_hl_fills_by_symbol(db, since_ts),
        "by_setup": get_hl_fills_by_setup(db, since_ts),
    }


def get_day_realized_pnl_usd(db: DatabaseManager, day_start_ms: int) -> float:
    """Sum realized USD PnL for all trades fully closed on or after day_start_ms.

    JOINs hl_trade_journal (has exit_px + side) with hl_fills (has size).
    Partial closes are not included — they have no journal row until the position
    fully exits. Returns 0.0 when the DB is empty or no trades match.
    """
    cursor = db.execute(
        """
        SELECT COALESCE(SUM(
            (j.exit_px - f.fill_px) * f.size *
            CASE WHEN j.side = 'long' THEN 1.0 ELSE -1.0 END
        ), 0.0)
        FROM hl_trade_journal j
        JOIN hl_fills f ON j.trade_id = f.trade_id
        WHERE j.exit_ts_ms >= ?
        """,
        (day_start_ms,),
    )
    row = cursor.fetchone()
    return float(row[0]) if row else 0.0


def clear_all_hl_fills(db: DatabaseManager) -> int:
    """DELETE all rows from hl_fills. Safe if table is empty. Returns rowcount."""
    cur = db.execute("DELETE FROM hl_fills")
    db.commit()
    return int(cur.rowcount or 0)
