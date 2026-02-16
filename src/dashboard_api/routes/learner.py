"""Learner endpoint — weights and health."""

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import learner_health, learner_weights_current
from redis_layer.operations import RedisOperations

router = APIRouter()


def _get_redis_ops() -> RedisOperations:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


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
