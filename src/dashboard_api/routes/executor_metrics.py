"""GET /api/executor/metrics — fill/reject/slippage counters."""

import logging
from typing import Optional

from fastapi import APIRouter, Depends

from dashboard_api.deps import get_redis_ops
from redis_layer.keys import executor_metrics
from redis_layer.operations import RedisOperations

logger = logging.getLogger("polyscalper.dashboard_api.executor_metrics")

router = APIRouter()

_ZERO = {
    "fill_count": 0,
    "reject_count": 0,
    "fill_rate": 0.0,
    "slippage_avg_bps": 0.0,
    "retry_count": 0,
    "last_updated_ts": None,
}


@router.get("/executor/metrics")
def get_executor_metrics(
    redis_ops: Optional[RedisOperations] = Depends(get_redis_ops),
) -> dict:
    """Return executor fill/reject counters with computed fill_rate and slippage_avg_bps.

    AC-K-05: returns zero-values (not 500) when executor:metrics key is absent.
    """
    if redis_ops is None:
        return _ZERO
    try:
        data = redis_ops.hash_get(executor_metrics())
    except Exception as e:
        logger.warning("executor_metrics read failed: %s", e)
        return _ZERO

    if not data:
        return _ZERO

    try:
        fill_count = int(data.get("fill_count", "0"))
        reject_count = int(data.get("reject_count", "0"))
        slippage_sum_bps = float(data.get("slippage_sum_bps", "0.0"))
        retry_count = int(data.get("retry_count", "0"))
        last_ts_raw = data.get("last_updated_ts")
        last_ts = float(last_ts_raw) if last_ts_raw else None
    except (ValueError, TypeError) as e:
        logger.warning("executor_metrics parse failed: %s", e)
        return _ZERO

    total = fill_count + reject_count
    fill_rate = fill_count / max(total, 1)
    slippage_avg_bps = slippage_sum_bps / max(fill_count, 1)

    return {
        "fill_count": fill_count,
        "reject_count": reject_count,
        "fill_rate": fill_rate,
        "slippage_avg_bps": slippage_avg_bps,
        "retry_count": retry_count,
        "last_updated_ts": last_ts,
    }
