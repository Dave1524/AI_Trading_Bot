"""Trade log endpoint — recent trades from Redis."""

import time
from typing import Any

from fastapi import APIRouter, HTTPException

from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from risk.trade_log_reader import get_trade_logs_since

router = APIRouter()


def _get_redis_ops() -> RedisOperations:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


@router.get("/trade-log")
def get_trade_log(hours: int = 24) -> dict[str, Any]:
    """Return trade log entries from last N hours (default 24)."""
    try:
        ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    since = time.time() - (hours * 3600)
    logs = get_trade_logs_since(ops, since, max_keys=500)
    # Convert TradeLog to JSON-serializable dict
    entries = []
    for t in logs:
        d = {
            "market_id": t.market_id,
            "direction": t.direction,
            "size": t.size,
            "outcome": t.outcome.value,
            "pnl_pct": t.pnl_pct,
            "timestamp_placed": t.timestamp_placed,
            "expected_cost_bps": t.expected_cost_bps,
            "realized_cost_bps": t.realized_cost_bps,
            "order_intent": t.order_intent.value,
            "filled": t.filled,
        }
        entries.append(d)
    return {"trades": entries, "count": len(entries)}
