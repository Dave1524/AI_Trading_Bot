"""Trade CRUD operations for SQLite persistence."""

import json
import logging
import time
from datetime import datetime, timezone

from contracts import TradeLog, TradeOutcome, OrderIntent, ExitReasonCode
from .database import DatabaseManager

logger = logging.getLogger(__name__)


def insert_trade(
    db: DatabaseManager,
    trade_id: str,
    log: TradeLog,
    btc_price_entry: float | None = None,
    btc_price_exit: float | None = None,
    volatility_regime: str | None = None,
    atr_pct: float | None = None,
    simulated: bool = True,
    hypothesis_ids: str | None = None,
    narrative_bias: float | None = None,
    learner_weights_snapshot: str | None = None,
) -> None:
    """Insert a trade into the trades table."""
    ts = log.timestamp_placed
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)

    db.execute(
        """INSERT OR IGNORE INTO trades (
            trade_id, market_id, direction, size, outcome, pnl_pct,
            timestamp_placed, timestamp_fill, expected_cost_bps, realized_cost_bps,
            order_intent, filled, setup_id, exit_reason_code, gas_usd, llm_usd,
            btc_price_entry, btc_price_exit, volatility_regime,
            hour_of_day, day_of_week, atr_pct, simulated, created_at,
            market_slug, hypothesis_ids, narrative_bias, learner_weights_snapshot
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            trade_id,
            log.market_id,
            log.direction,
            log.size,
            log.outcome.value,
            log.pnl_pct,
            log.timestamp_placed,
            log.timestamp_fill,
            log.expected_cost_bps,
            log.realized_cost_bps,
            log.order_intent.value,
            int(log.filled),
            log.setup_id,
            log.exit_reason_code.value,
            log.gas_usd,
            log.llm_usd,
            btc_price_entry,
            btc_price_exit,
            volatility_regime,
            dt.hour,
            dt.weekday(),
            atr_pct,
            int(simulated),
            time.time(),
            getattr(log, "market_slug", None),
            hypothesis_ids,
            narrative_bias,
            learner_weights_snapshot,
        ),
    )
    db.commit()


def get_trades_since(db: DatabaseManager, since_ts: float, limit: int = 500) -> list[dict]:
    """Get trades since a timestamp, ordered by timestamp_placed."""
    cursor = db.execute(
        "SELECT * FROM trades WHERE timestamp_placed >= ? ORDER BY timestamp_placed LIMIT ?",
        (since_ts, limit),
    )
    return [dict(row) for row in cursor.fetchall()]


def get_win_rate(db: DatabaseManager, since_ts: float | None = None, regime: str | None = None) -> float:
    """Compute win rate for filled trades, optionally filtered by time and regime."""
    conditions = ["filled = 1", "outcome IN ('win', 'loss')"]
    params: list = []
    if since_ts is not None:
        conditions.append("timestamp_placed >= ?")
        params.append(since_ts)
    if regime is not None:
        conditions.append("volatility_regime = ?")
        params.append(regime)

    where = " AND ".join(conditions)
    cursor = db.execute(f"SELECT outcome FROM trades WHERE {where}", tuple(params))
    rows = cursor.fetchall()
    if not rows:
        return 0.0
    wins = sum(1 for r in rows if r["outcome"] == TradeOutcome.WIN.value)
    return wins / len(rows)


def get_performance_by_hour(db: DatabaseManager, since_ts: float | None = None) -> list[dict]:
    """Get win rate grouped by hour of day."""
    conditions = ["filled = 1", "outcome IN ('win', 'loss')"]
    params: list = []
    if since_ts is not None:
        conditions.append("timestamp_placed >= ?")
        params.append(since_ts)

    where = " AND ".join(conditions)
    cursor = db.execute(
        f"""SELECT hour_of_day,
            COUNT(*) as total,
            SUM(CASE WHEN outcome = 'win' THEN 1 ELSE 0 END) as wins,
            AVG(pnl_pct) as avg_pnl
        FROM trades WHERE {where}
        GROUP BY hour_of_day ORDER BY hour_of_day""",
        tuple(params),
    )
    return [dict(row) for row in cursor.fetchall()]


def get_performance_by_regime(db: DatabaseManager, since_ts: float | None = None) -> list[dict]:
    """Get win rate grouped by volatility regime."""
    conditions = ["filled = 1", "outcome IN ('win', 'loss')", "volatility_regime IS NOT NULL"]
    params: list = []
    if since_ts is not None:
        conditions.append("timestamp_placed >= ?")
        params.append(since_ts)

    where = " AND ".join(conditions)
    cursor = db.execute(
        f"""SELECT volatility_regime,
            COUNT(*) as total,
            SUM(CASE WHEN outcome = 'win' THEN 1 ELSE 0 END) as wins,
            AVG(pnl_pct) as avg_pnl
        FROM trades WHERE {where}
        GROUP BY volatility_regime""",
        tuple(params),
    )
    return [dict(row) for row in cursor.fetchall()]


def get_performance_by_setup(db: DatabaseManager, since_ts: float | None = None) -> list[dict]:
    """Get win rate grouped by setup_id (hypothesis)."""
    conditions = ["filled = 1", "outcome IN ('win', 'loss')"]
    params: list = []
    if since_ts is not None:
        conditions.append("timestamp_placed >= ?")
        params.append(since_ts)

    where = " AND ".join(conditions)
    cursor = db.execute(
        f"""SELECT setup_id,
            COUNT(*) as total,
            SUM(CASE WHEN outcome = 'win' THEN 1 ELSE 0 END) as wins,
            AVG(pnl_pct) as avg_pnl
        FROM trades WHERE {where}
        GROUP BY setup_id""",
        tuple(params),
    )
    return [dict(row) for row in cursor.fetchall()]


def get_trade_count(db: DatabaseManager) -> int:
    """Total number of trades."""
    cursor = db.execute("SELECT COUNT(*) as cnt FROM trades")
    row = cursor.fetchone()
    return row["cnt"] if row else 0


def _has_column(db: DatabaseManager, column_name: str) -> bool:
    """Return True when trades table has the requested column."""
    cursor = db.execute("PRAGMA table_info(trades)")
    columns = {row["name"] for row in cursor.fetchall()}
    return column_name in columns


def get_trades_by_market(db: DatabaseManager) -> list[dict]:
    """Group trades by market slug (fallback: market_id)."""
    market_expr = "COALESCE(market_slug, market_id)" if _has_column(db, "market_slug") else "market_id"
    cursor = db.execute(
        f"""SELECT {market_expr} AS market_slug,
            COUNT(*) AS trade_count,
            CASE WHEN COUNT(*) = 0 THEN 0.0
                ELSE CAST(SUM(CASE WHEN outcome = 'win' THEN 1 ELSE 0 END) AS REAL) / COUNT(*)
            END AS win_rate,
            COALESCE(SUM(pnl_pct), 0.0) AS total_pnl_usdc,
            COALESCE(AVG(pnl_pct), 0.0) AS avg_pnl_usdc
        FROM trades
        GROUP BY {market_expr}
        ORDER BY trade_count DESC"""
    )
    return [dict(row) for row in cursor.fetchall()]


def get_trades_by_setup_summary(db: DatabaseManager) -> list[dict]:
    """Group trades by setup_id with counts, win-rate, and pnl summary."""
    cursor = db.execute(
        """SELECT setup_id,
            COUNT(*) AS trade_count,
            CASE WHEN COUNT(*) = 0 THEN 0.0
                ELSE CAST(SUM(CASE WHEN outcome = 'win' THEN 1 ELSE 0 END) AS REAL) / COUNT(*)
            END AS win_rate,
            COALESCE(SUM(pnl_pct), 0.0) AS total_pnl_usdc,
            COALESCE(AVG(pnl_pct), 0.0) AS avg_pnl_usdc
        FROM trades
        GROUP BY setup_id
        ORDER BY trade_count DESC"""
    )
    return [dict(row) for row in cursor.fetchall()]


def get_trades_by_setup(db: DatabaseManager) -> list[dict]:
    """Alias for grouped setup summary."""
    return get_trades_by_setup_summary(db)


def get_trades_by_exit_reason(db: DatabaseManager) -> list[dict]:
    """Group trades by exit_reason_code with count and total pnl."""
    cursor = db.execute(
        """SELECT exit_reason_code,
            COUNT(*) AS count,
            COALESCE(SUM(pnl_pct), 0.0) AS total_pnl_usdc
        FROM trades
        GROUP BY exit_reason_code
        ORDER BY count DESC"""
    )
    return [dict(row) for row in cursor.fetchall()]


def get_trades_filtered(
    db: DatabaseManager,
    market_id: str | None = None,
    setup_id: str | None = None,
    outcome: str | None = None,
    offset: int = 0,
    limit: int = 50,
) -> tuple[list[dict], int]:
    """Return filtered trades and total rows matching filters."""
    conditions: list[str] = []
    params: list = []
    if market_id:
        conditions.append("market_id = ?")
        params.append(market_id)
    if setup_id:
        conditions.append("setup_id = ?")
        params.append(setup_id)
    if outcome:
        conditions.append("outcome = ?")
        params.append(outcome)

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    total_cursor = db.execute(f"SELECT COUNT(*) AS cnt FROM trades {where}", tuple(params))
    total_row = total_cursor.fetchone()
    total = int(total_row["cnt"]) if total_row else 0

    page_cursor = db.execute(
        f"""SELECT * FROM trades
        {where}
        ORDER BY timestamp_placed DESC
        LIMIT ? OFFSET ?""",
        tuple([*params, limit, offset]),
    )
    return [dict(row) for row in page_cursor.fetchall()], total


def get_trade_context(db: DatabaseManager, trade_id: str) -> dict | None:
    """Return decision context for a single trade, or None if not found."""
    market_expr = "COALESCE(market_slug, market_id)" if _has_column(db, "market_slug") else "market_id"
    cursor = db.execute(
        f"""SELECT trade_id, hypothesis_ids, narrative_bias,
                   learner_weights_snapshot, timestamp_placed AS ts_open,
                   {market_expr} AS market_slug
            FROM trades WHERE trade_id = ? LIMIT 1""",
        (trade_id,),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    result = dict(row)
    # Parse JSON fields with safe defaults
    raw_hyp = result.get("hypothesis_ids")
    if raw_hyp:
        try:
            result["hypothesis_ids"] = json.loads(raw_hyp)
        except (json.JSONDecodeError, TypeError):
            result["hypothesis_ids"] = []
    else:
        result["hypothesis_ids"] = []

    raw_weights = result.get("learner_weights_snapshot")
    if raw_weights:
        try:
            result["learner_weights"] = json.loads(raw_weights)
        except (json.JSONDecodeError, TypeError):
            result["learner_weights"] = None
    else:
        result["learner_weights"] = None
    result.pop("learner_weights_snapshot", None)
    return result
