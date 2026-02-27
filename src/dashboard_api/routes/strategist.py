"""Dashboard routes for Strategist agent."""

import json
from fastapi import APIRouter, Depends

from dashboard_api.deps import get_redis_ops
from redis_layer.keys import strategist_overrides
from redis_layer.operations import RedisOperations

router = APIRouter(prefix="/api/strategist", tags=["strategist"])


@router.get("/current-overrides")
async def get_current_overrides(redis_ops: RedisOperations = Depends(get_redis_ops)):
    """Get current strategist parameter overrides."""
    raw = redis_ops.string_get(strategist_overrides())
    if not raw:
        return {"overrides": {}}
    return {"overrides": json.loads(raw)}


@router.get("/decisions")
async def get_decisions(redis_ops: RedisOperations = Depends(get_redis_ops)):
    """Get recent strategist decisions from SQLite (if available)."""
    # SQLite access from dashboard requires the db to be passed in
    # For now, return from Redis overrides history
    raw = redis_ops.string_get(strategist_overrides())
    overrides = json.loads(raw) if raw else {}
    return {
        "active_overrides": overrides,
        "note": "Full decision history available via SQLite /api/strategist/history endpoint",
    }
