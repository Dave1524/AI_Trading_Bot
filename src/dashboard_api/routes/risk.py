"""GET /api/risk/events — veto event history from sorted set."""

import json
import logging
from typing import Optional

from fastapi import APIRouter, Depends

from dashboard_api.deps import get_redis_ops
from redis_layer.keys import risk_events
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.dashboard_api.risk_events")

router = APIRouter()

_EMPTY = {"events": [], "count": 0}


@router.get("/risk/events")
def get_risk_events(
    limit: int = 100,
    since_ts: Optional[float] = None,
    redis_ops: Optional[RedisOperations] = Depends(get_redis_ops),
) -> dict:
    """Return last N risk veto events, newest first.

    AC-K-01: returns [] when no events recorded (not 500).
    """
    if redis_ops is None:
        return _EMPTY
    try:
        items = redis_ops.sorted_set_rev_range_by_rank(
            risk_events(), 0, limit - 1, withscores=True
        )
    except Exception as e:
        logger.warning("risk_events read failed: %s", e)
        return _EMPTY

    events = []
    for member, score in items:
        if since_ts is not None and score < since_ts:
            continue
        try:
            data = json.loads(member)
            data["ts"] = score
            events.append(data)
        except (json.JSONDecodeError, TypeError):
            continue

    return {"events": events, "count": len(events)}
