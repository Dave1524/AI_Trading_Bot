"""Trade log endpoint — recent trades from Redis."""

import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

_TZ = ZoneInfo("Europe/Amsterdam")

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
    entries = []
    for t in logs:
        d = {
            "trade_id": f"{t.market_id}:{int(t.timestamp_placed)}",
            "market_id": t.market_id,
            "market_slug": t.market_slug if t.market_slug else None,
            "direction": t.direction,
            "size": t.size,
            "outcome": t.outcome.value,
            "pnl_pct": t.pnl_pct,
            "timestamp_placed": t.timestamp_placed,
            "timestamp_fill": t.timestamp_fill,
            "expected_cost_bps": t.expected_cost_bps,
            "realized_cost_bps": t.realized_cost_bps,
            "order_intent": t.order_intent.value,
            "filled": t.filled,
            "setup_id": t.setup_id,
            "exit_reason_code": t.exit_reason_code.value,
            "gas_usd": t.gas_usd,
            "llm_usd": t.llm_usd,
        }
        entries.append(d)
    return {"trades": entries, "count": len(entries)}


@router.get("/trade-log/latest-events")
def get_latest_trade_events(limit: int = 20) -> dict[str, Any]:
    """Return recent trades formatted as event entries for the system log."""
    try:
        ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")
    since = time.time() - 86400  # last 24h
    logs = get_trade_logs_since(ops, since, max_keys=500)
    # Sort by timestamp descending, take limit
    logs.sort(key=lambda t: t.timestamp_placed, reverse=True)
    logs = logs[:limit]

    events = []
    for t in logs:
        pnl = t.pnl_pct
        outcome = t.outcome.value
        ts = datetime.fromtimestamp(t.timestamp_placed, tz=_TZ).strftime("%H:%M:%S")
        pnl_display = pnl * 100
        msg = (
            f"{'WIN' if outcome == 'win' else 'LOSS'} "
            f"{'+' if pnl_display >= 0 else ''}{pnl_display:.2f}% | "
            f"{t.direction} {t.setup_id} | ${t.size:.2f}"
        )
        events.append({
            "trade_id": f"{t.market_id}:{int(t.timestamp_placed)}",
            "type": "trade",
            "time": ts,
            "outcome": outcome,
            "direction": t.direction,
            "pnl_pct": pnl,
            "setup_id": t.setup_id,
            "size": t.size,
            "msg": msg,
            "market_id": t.market_id,
            "exit_reason_code": t.exit_reason_code.value,
            "timestamp_placed": t.timestamp_placed,
            "timestamp_fill": t.timestamp_fill,
            "expected_cost_bps": t.expected_cost_bps,
            "realized_cost_bps": t.realized_cost_bps,
            "gas_usd": t.gas_usd,
            "llm_usd": t.llm_usd,
        })
    return {"events": events, "count": len(events)}
