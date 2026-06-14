"""Health endpoint — Redis + agent heartbeats."""

import time
from typing import Any

from fastapi import APIRouter, HTTPException

from redis_layer.keys import system_health

router = APIRouter()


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
    """Return Redis status and live agent heartbeats (system:health:*).

    Enumerates whichever heartbeat keys actually exist, so the endpoint is
    track-agnostic — it reports the Hyperliquid (hl_*) agents and the Polymarket
    agents alike, instead of assuming a fixed roster (which reported live agents
    as "disconnected" whenever the running track didn't match the hardcoded list).
    """
    try:
        client, ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    try:
        client.ping()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis ping failed: {e}")

    prefix = system_health("")
    agents: dict[str, dict] = {}
    for key in ops.keys_scan(f"{prefix}*"):
        raw = ops.string_get(key)
        agents[key[len(prefix):]] = {
            "connected": raw is not None,
            "last_seen": raw if raw else None,
        }
    return {
        "redis": "ok",
        "timestamp": time.time(),
        "agents": agents,
    }
