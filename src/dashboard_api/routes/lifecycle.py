"""Dashboard routes for Market Lifecycle."""

import json
from fastapi import APIRouter, Depends

from dashboard_api.deps import get_redis_ops
from redis_layer.keys import pipeline_lifecycle
from redis_layer.operations import RedisOperations

router = APIRouter(prefix="/api/lifecycle", tags=["lifecycle"])


@router.get("")
async def get_lifecycle(redis_ops: RedisOperations = Depends(get_redis_ops)):
    """Get current market lifecycle state."""
    raw = redis_ops.string_get(pipeline_lifecycle())
    if not raw:
        return {"state": "unknown", "message": "No lifecycle data available"}
    return json.loads(raw)
