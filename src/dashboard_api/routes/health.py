"""Health endpoint — Redis + agent heartbeats."""

import time
from typing import Any

from fastapi import APIRouter, HTTPException

from redis_layer.keys import system_health

router = APIRouter()

AGENT_NAMES = ["data_pipeline", "ta", "risk", "executor", "narrative", "learner"]


def _get_redis_ops():
    from config.loader import load_config
    from redis_layer.client import RedisClient
    from redis_layer.operations import RedisOperations
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return client, RedisOperations(client)


@router.get("/health")
def get_health() -> dict[str, Any]:
    """Return Redis status and agent heartbeats (system:health:*)."""
    try:
        client, ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    try:
        client.ping()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis ping failed: {e}")

    agents: dict[str, dict] = {}
    for name in AGENT_NAMES:
        key = system_health(name)
        raw = ops.string_get(key)
        agents[name] = {
            "connected": raw is not None,
            "last_seen": raw if raw else None,
        }
    return {
        "redis": "ok",
        "timestamp": time.time(),
        "agents": agents,
    }
