"""Strategist + parameter snapshot CRUD for SQLite persistence."""

import json
import logging
import time

from .database import DatabaseManager

logger = logging.getLogger(__name__)


def insert_strategist_decision(
    db: DatabaseManager,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cost_usd: float,
    prompt_summary: str,
    response_raw: str,
    decisions: list[dict],
    review_type: str = "regular",
) -> int:
    """Insert a strategist decision audit trail. Returns the row ID."""
    cursor = db.execute(
        """INSERT INTO strategist_decisions (
            model, prompt_tokens, completion_tokens, cost_usd,
            prompt_summary, response_raw, decisions_json, review_type, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            model,
            prompt_tokens,
            completion_tokens,
            cost_usd,
            prompt_summary,
            response_raw,
            json.dumps(decisions),
            review_type,
            time.time(),
        ),
    )
    db.commit()
    return cursor.lastrowid


def get_recent_decisions(db: DatabaseManager, limit: int = 5) -> list[dict]:
    """Get the most recent strategist decisions."""
    cursor = db.execute(
        "SELECT * FROM strategist_decisions ORDER BY timestamp DESC LIMIT ?",
        (limit,),
    )
    rows = [dict(row) for row in cursor.fetchall()]
    for row in rows:
        if row.get("decisions_json"):
            row["decisions"] = json.loads(row["decisions_json"])
    return rows


def insert_parameter_snapshot(
    db: DatabaseManager,
    source: str,
    parameter_path: str,
    old_value: str | None,
    new_value: str,
    reason: str | None = None,
) -> None:
    """Record a parameter change."""
    db.execute(
        """INSERT INTO parameter_snapshots (
            source, parameter_path, old_value, new_value, reason, timestamp
        ) VALUES (?, ?, ?, ?, ?, ?)""",
        (source, parameter_path, old_value, new_value, reason, time.time()),
    )
    db.commit()


def get_parameter_history(
    db: DatabaseManager,
    parameter_path: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Get parameter change history."""
    if parameter_path:
        cursor = db.execute(
            "SELECT * FROM parameter_snapshots WHERE parameter_path = ? ORDER BY timestamp DESC LIMIT ?",
            (parameter_path, limit),
        )
    else:
        cursor = db.execute(
            "SELECT * FROM parameter_snapshots ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
    return [dict(row) for row in cursor.fetchall()]


def insert_regime_history(
    db: DatabaseManager,
    regime: str,
    volatility_bucket: str,
    confidence: float,
    atr_pct: float | None = None,
) -> None:
    """Record a regime detection event."""
    db.execute(
        """INSERT INTO regime_history (
            regime, volatility_bucket, confidence, atr_pct, timestamp
        ) VALUES (?, ?, ?, ?, ?)""",
        (regime, volatility_bucket, confidence, atr_pct, time.time()),
    )
    db.commit()


def get_recent_regimes(db: DatabaseManager, limit: int = 20) -> list[dict]:
    """Get recent regime history."""
    cursor = db.execute(
        "SELECT * FROM regime_history ORDER BY timestamp DESC LIMIT ?",
        (limit,),
    )
    return [dict(row) for row in cursor.fetchall()]
