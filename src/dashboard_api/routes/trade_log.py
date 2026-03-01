"""Trade log endpoints — SQLite aggregation + Redis recent events."""

from functools import lru_cache
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

_TZ = ZoneInfo("Europe/Amsterdam")

from fastapi import APIRouter, HTTPException, Query

from config.loader import load_config
from dashboard_api.models.trade_log_models import (
    ExitReasonRow,
    MarketSummaryRow,
    SetupSummaryRow,
    TradeContextResponse,
    TradeListResponse,
    TradeRow,
)
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from risk.trade_log_reader import get_trade_logs_since
from storage.database import DatabaseManager
from storage.trade_repo import (
    get_trade_context,
    get_trades_by_exit_reason,
    get_trades_by_market,
    get_trades_by_setup,
    get_trades_filtered,
)

router = APIRouter()


def _get_redis_ops() -> RedisOperations:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


@lru_cache(maxsize=1)
def _get_storage_db() -> DatabaseManager:
    config = load_config()
    db = DatabaseManager(config.storage.sqlite_path)
    db.initialize()
    return db


@router.get("/trade-log/markets", response_model=list[MarketSummaryRow])
def get_trade_log_by_market() -> list[MarketSummaryRow]:
    """Aggregated trade stats grouped by market_slug (fallback: market_id)."""
    try:
        db = _get_storage_db()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Storage unavailable: {e}")
    return [MarketSummaryRow(**row) for row in get_trades_by_market(db)]


@router.get("/trade-log/setups", response_model=list[SetupSummaryRow])
def get_trade_log_by_setup() -> list[SetupSummaryRow]:
    """Aggregated trade stats grouped by setup_id."""
    try:
        db = _get_storage_db()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Storage unavailable: {e}")
    return [SetupSummaryRow(**row) for row in get_trades_by_setup(db)]


@router.get("/trade-log/exit-reasons", response_model=list[ExitReasonRow])
def get_trade_log_by_exit_reason() -> list[ExitReasonRow]:
    """Aggregated trade stats grouped by exit_reason_code."""
    try:
        db = _get_storage_db()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Storage unavailable: {e}")
    return [ExitReasonRow(**row) for row in get_trades_by_exit_reason(db)]


@router.get("/trade-log/{trade_id}/context", response_model=TradeContextResponse)
def get_trade_context_endpoint(trade_id: str) -> TradeContextResponse:
    """Return decision context for a single trade."""
    try:
        db = _get_storage_db()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Storage unavailable: {e}")
    ctx = get_trade_context(db, trade_id)
    if ctx is None:
        raise HTTPException(status_code=404, detail=f"Trade {trade_id} not found")
    return TradeContextResponse(**ctx)


@router.get("/trade-log")
def get_trade_log(
    market_id: str | None = None,
    setup_id: str | None = None,
    outcome: str | None = Query(default=None, pattern="^(win|loss|abstain)$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1),
) -> dict[str, Any]:
    """Return filtered/paginated trades from SQLite."""
    capped_limit = min(limit, 200)
    try:
        db = _get_storage_db()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Storage unavailable: {e}")

    rows, total = get_trades_filtered(
        db=db,
        market_id=market_id,
        setup_id=setup_id,
        outcome=outcome,
        offset=offset,
        limit=capped_limit,
    )
    items = []
    for row in rows:
        items.append(
            TradeRow(
                trade_id=row["trade_id"],
                market_id=row["market_id"],
                direction=row["direction"],
                size=row["size"],
                outcome=row["outcome"],
                pnl_pct=row["pnl_pct"],
                timestamp_placed=row["timestamp_placed"],
                timestamp_fill=row["timestamp_fill"],
                expected_cost_bps=row["expected_cost_bps"],
                realized_cost_bps=row["realized_cost_bps"],
                order_intent=row["order_intent"],
                filled=bool(row["filled"]),
                setup_id=row.get("setup_id"),
                exit_reason_code=row.get("exit_reason_code"),
                gas_usd=row.get("gas_usd"),
                llm_usd=row.get("llm_usd"),
                market_slug=row.get("market_slug"),
            )
        )
    response = TradeListResponse(items=items, total=total, offset=offset, limit=capped_limit).model_dump()
    # Backward compatibility for existing dashboard consumers.
    response["trades"] = response["items"]
    response["count"] = response["total"]
    return response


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
