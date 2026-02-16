"""Risk state endpoint — risk:portfolio."""

from typing import Any

from fastapi import APIRouter, HTTPException

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import risk_portfolio
from redis_layer.operations import RedisOperations

router = APIRouter()


def _get_redis_ops() -> RedisOperations:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


@router.get("/risk")
def get_risk() -> dict[str, Any]:
    """Return risk:portfolio state."""
    try:
        ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    data = ops.hash_get(risk_portfolio())
    return {"risk_portfolio": data or {}}
