"""Positions endpoint — open positions from risk:portfolio and trade log."""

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


@router.get("/positions")
def get_positions() -> dict[str, Any]:
    """Return risk portfolio state (open positions info from risk:portfolio)."""
    try:
        ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    data = ops.hash_get(risk_portfolio())
    if not data:
        return {"positions": [], "risk_status": "unknown"}
    # RiskPortfolioState: status, max_size_pct, reason, timestamp, open_positions
    return {
        "risk_portfolio": data,
        "status": data.get("status", "unknown"),
    }
