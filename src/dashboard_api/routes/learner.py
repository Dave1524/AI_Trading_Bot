"""Learner endpoint — weights and health."""

import json
import logging
import time
from typing import Any, Optional

from fastapi import APIRouter, HTTPException

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import learner_gate_state, learner_health, learner_weights_current
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager

logger = logging.getLogger("polyscalper.dashboard_api.learner")

router = APIRouter()


def _get_redis_ops() -> RedisOperations:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


def _open_weight_history_db() -> Optional[DatabaseManager]:
    """Open the trades SQLite DB (contains learner_weight_history table)."""
    try:
        db = DatabaseManager(load_config().storage.sqlite_path)
        db.initialize()
        return db
    except Exception as e:
        logger.warning("Could not open weight history DB: %s", e)
        return None


@router.get("/learner/weights/history")
def get_weights_history(limit: int = 50) -> dict[str, Any]:
    """Return time-ordered weight snapshots from SQLite.

    AC-K-03: weights returned as parsed dict, not raw JSON string.
    Returns empty list (not 500) on DB error or missing table.
    """
    db = _open_weight_history_db()
    if db is None:
        return {"history": [], "count": 0}
    try:
        rows = db.execute(
            "SELECT ts, weights_json, trigger FROM learner_weight_history ORDER BY ts DESC LIMIT ?",
            (limit,),
        ).fetchall()
    except Exception as e:
        logger.warning("learner_weight_history query failed: %s", e)
        return {"history": [], "count": 0}

    history = []
    for row in rows:
        try:
            raw_weights = json.loads(row[1])
            weights = {k: float(v) for k, v in raw_weights.items()}
        except (json.JSONDecodeError, ValueError, TypeError):
            weights = {}
        history.append({
            "ts": row[0],
            "weights": weights,
            "trigger": row[2],
        })

    return {"history": history, "count": len(history)}


@router.get("/learner")
def get_learner() -> dict[str, Any]:
    """Return learner:weights:current and learner:health."""
    try:
        ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    weights_data = ops.hash_get(learner_weights_current())
    health_raw = ops.string_get(learner_health())
    health = {}
    if health_raw:
        try:
            health = json.loads(health_raw)
        except (json.JSONDecodeError, TypeError):
            pass
    return {
        "weights": weights_data or {"ta": "1.0", "narrative": "0.0", "learner": "0.0"},
        "health": health,
    }


@router.get("/learner/gate")
def get_gate_state() -> dict[str, Any]:
    """Return the learner drift/regime gate state (Story 244) for operator visibility."""
    try:
        ops = _get_redis_ops()
        raw = ops.string_get(learner_gate_state())
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    if not raw:
        return {"status": "unknown", "reason": "no_gate_state_yet"}
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {"status": "unknown", "reason": "unparseable_gate_state"}


@router.get("/learner/cutover/preflight")
def get_cutover_preflight() -> dict[str, Any]:
    """Run the read-only live-cutover preflight (Story 244). Never flips paper_mode."""
    from learner.live_cutover import evaluate_live_cutover_preflight

    try:
        config = load_config()
        client = RedisClient(config.redis)
        client.connect()
        ops = RedisOperations(client)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    storage_db = _open_weight_history_db()
    preflight = evaluate_live_cutover_preflight(ops, config, storage_db, now=time.time())
    return preflight.to_dict()
