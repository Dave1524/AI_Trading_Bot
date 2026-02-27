"""Trade CRUD operations for SQLite persistence."""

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
            hour_of_day, day_of_week, atr_pct, simulated, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
