"""Dashboard routes for Strategist agent."""

import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends

from config.loader import load_config
from dashboard_api.deps import get_redis_ops
from redis_layer.keys import strategist_overrides
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager
from storage.strategist_repo import get_recent_decisions

logger = logging.getLogger("polyscalper.dashboard_api.strategist")

router = APIRouter(prefix="/api/strategist", tags=["strategist"])


def _open_decisions_db() -> Optional[DatabaseManager]:
    """Open the trades SQLite DB for strategist_decisions queries."""
    try:
        db = DatabaseManager(load_config().storage.sqlite_path)
        db.initialize()
        return db
    except Exception as e:
        logger.warning("Could not open decisions DB: %s", e)
        return None


@router.get("/current-overrides")
async def get_current_overrides(redis_ops: RedisOperations = Depends(get_redis_ops)):
    """Get current strategist parameter overrides."""
    raw = redis_ops.string_get(strategist_overrides())
    if not raw:
        return {"overrides": {}}
    return {"overrides": json.loads(raw)}


@router.get("/decisions")
async def get_decisions(limit: int = 50) -> dict:
    """Return recent strategist decision history from SQLite.

    AC-K-06: returns rows with ts, model, decisions, review_type, cost_usd.
    Falls back gracefully if DB unavailable.
    """
    db = _open_decisions_db()
    if db is None:
        return {"decisions": [], "count": 0}
    try:
        rows = get_recent_decisions(db, limit=limit)
    except Exception as e:
        logger.warning("get_recent_decisions failed: %s", e)
        return {"decisions": [], "count": 0}
    return {"decisions": rows, "count": len(rows)}
