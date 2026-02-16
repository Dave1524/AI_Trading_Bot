"""Metrics endpoint — STRAT-005 success metrics via compute_all_metrics."""

import time
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException

from config.loader import load_config
from metrics.pipeline import AllMetrics, compute_all_metrics
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations

router = APIRouter()


def _get_redis_ops() -> RedisOperations:
    from redis_layer.client import RedisClient
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


def _metrics_to_dict(m: AllMetrics) -> dict[str, Any]:
    return {
        "win_rate": asdict(m.win_rate),
        "profitability": asdict(m.profitability),
        "cost_per_trade": asdict(m.cost_per_trade),
        "learning_improvement": asdict(m.learning_improvement),
        "reliability": asdict(m.reliability),
        "daily_trades": asdict(m.daily_trades),
    }


@router.get("/metrics")
def get_metrics() -> dict[str, Any]:
    """Return all STRAT-005 success metrics (PnL, cost, win rate, etc.)."""
    try:
        ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    config = load_config()
    period_end = time.time()
    try:
        all_m = compute_all_metrics(ops, config, period_end)
        return {
            "timestamp": period_end,
            "metrics": _metrics_to_dict(all_m),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
