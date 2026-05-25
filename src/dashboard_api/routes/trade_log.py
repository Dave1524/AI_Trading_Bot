"""Trade log endpoints — SQLite aggregation + Redis recent events."""

import logging
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

_TZ = ZoneInfo("Europe/Amsterdam")

from fastapi import APIRouter, HTTPException, Query

logger = logging.getLogger(__name__)

from config.loader import load_config
from dashboard_api.models.trade_log_models import (
    ExitReasonRow,
    ExitReasonsResponse,
    MarketSummaryRow,
    SetupSummaryRow,
    TradeContextResponse,
    TradeListResponse,
    TradeRow,
)
from redis_layer.client import RedisClient
from redis_layer.keys import trade_pending
from redis_layer.operations import RedisOperations
from risk.trade_log_reader import get_trade_log_entries_since, get_trade_logs_since
from storage.database import DatabaseManager
from storage.trade_repo import (
    get_trade_context,
    get_trade_count,
    get_trades_by_exit_reason,
    get_trades_by_market,
    get_trades_by_setup,
    get_trades_filtered,
)

router = APIRouter()

# Monitoring: last GET /trade-log response (source + count) for diagnostics
_last_trade_log_response: dict[str, Any] = {"source": None, "count": 0, "ts": 0}


def _get_redis_ops() -> RedisOperations:
    config = load_config()
    client = RedisClient(config.redis)
    client.connect()
    return RedisOperations(client)


_db_instance: DatabaseManager | None = None
_db_configured_path: str | None = None


def _get_storage_db() -> DatabaseManager:
    global _db_instance, _db_configured_path
    config = load_config()
    path = config.storage.sqlite_path
    if _db_instance is None or _db_configured_path != path:
        _db_instance = DatabaseManager(path)
        _db_instance.initialize()
        _db_configured_path = path
    return _db_instance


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


@router.get("/trade-log/exit-reasons", response_model=ExitReasonsResponse)
def get_trade_log_by_exit_reason() -> ExitReasonsResponse:
    """Aggregated trade stats grouped by exit_reason_code."""
    try:
        db = _get_storage_db()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Storage unavailable: {e}")
    return ExitReasonsResponse(
        exit_reasons=[ExitReasonRow(**row) for row in get_trades_by_exit_reason(db)],
    )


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
    """Return filtered/paginated trades from SQLite, with Redis fallback when SQLite is empty."""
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

    source = "sqlite"
    # Fallback: when no filters and SQLite has no trades, show Redis-only trades (e.g. executor without storage_db)
    if total == 0 and offset == 0 and market_id is None and setup_id is None and outcome is None:
        try:
            logger.info("[trade-log] SQLite empty; attempting Redis fallback for command center")
            ops = _get_redis_ops()
            # Use 30-day window to avoid excluding trades due to clock skew or older runs
            since = time.time() - (86400 * 30)
            entries = get_trade_log_entries_since(ops, since, max_keys=500)
            logger.info("[trade-log] Redis fallback: %d trade log entries found", len(entries))
            source = "redis"
            # Newest first for display; apply offset/limit
            entries_desc = list(reversed(entries))[offset : offset + capped_limit]
            for tid, log in entries_desc:
                try:
                    items.append(
                        TradeRow(
                            trade_id=tid,
                            market_id=log.market_id,
                            direction=log.direction,
                            size=log.size,
                            outcome=log.outcome.value,
                            pnl_pct=log.pnl_pct,
                            timestamp_placed=log.timestamp_placed,
                            timestamp_fill=log.timestamp_fill,
                            expected_cost_bps=log.expected_cost_bps,
                            realized_cost_bps=log.realized_cost_bps,
                            order_intent=log.order_intent.value,
                            filled=log.filled,
                            setup_id=log.setup_id or None,
                            exit_reason_code=log.exit_reason_code.value,
                            gas_usd=log.gas_usd,
                            llm_usd=log.llm_usd,
                            market_slug=log.market_slug,
                        )
                    )
                except (ValueError, TypeError, KeyError) as e:
                    logger.warning("[trade-log] Skip malformed Redis entry %s: %s", tid, e)
            total = len(entries)
        except Exception as e:
            logger.exception("[trade-log] Redis fallback failed: %s", e)

    response = TradeListResponse(items=items, total=total, offset=offset, limit=capped_limit).model_dump()
    # Backward compatibility for existing dashboard consumers.
    response["trades"] = response["items"]
    response["count"] = response["total"]
    # Monitoring: expose source and count so frontend can show "N trades (source: Redis/SQLite)"
    response["_meta"] = {"source": source, "count": total}
    _last_trade_log_response["source"] = source
    _last_trade_log_response["count"] = total
    _last_trade_log_response["ts"] = time.time()
    return response


@router.get("/trade-log/diagnostics")
def get_trade_log_diagnostics() -> dict[str, Any]:
    """Return trade-log pipeline status for monitoring: Redis key count, SQLite total, last API response.

    Use this to verify trades are written (Redis/SQLite) and wired to the frontend (last_response).
    """
    out: dict[str, Any] = {
        "redis_key_count": None,
        "sqlite_total": None,
        "last_response": dict(_last_trade_log_response),
    }
    try:
        db = _get_storage_db()
        out["sqlite_total"] = get_trade_count(db)
    except Exception as e:
        out["sqlite_error"] = str(e)
    try:
        ops = _get_redis_ops()
        keys = ops.keys_scan("trade:log:*", count=10_000, page_size=500)
        out["redis_key_count"] = len(keys)
    except Exception as e:
        out["redis_error"] = str(e)
    return out


@router.get("/pending-positions")
def get_pending_positions() -> dict[str, Any]:
    """Return all currently open paper positions from trade:pending:* Redis keys.

    Use to see what is in-flight before settlement writes to trade:log.
    """
    try:
        ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")

    keys = ops.keys_scan("trade:pending:*", count=10_000, page_size=500)
    positions: list[dict[str, Any]] = []
    for key in keys:
        h = ops.hash_get(key)
        if not h:
            continue
        item = dict(h)
        item.setdefault("status", "open")
        positions.append(item)
    return {"count": len(positions), "positions": positions}


@router.get("/debug/trades")
def get_debug_trades(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    """Return last N trade log entries from Redis only — no SQLite.

    Use for smoke-test verification and debugging when SQLite is unavailable.
    Returns:  {"count": N, "source": "redis", "trades": [...]}
    Each trade dict is the raw Redis hash (string values) plus "trade_id".
    Pending (open) entries from trade:pending:* are included with status=open;
    settled entries from trade:log:* have status=closed.
    """
    capped_limit = min(limit, 100)
    try:
        ops = _get_redis_ops()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Redis unavailable: {e}")

    def _ts(entry: tuple[str, dict[str, str]]) -> float:
        _, h = entry
        try:
            return float(h.get("timestamp_placed", h.get("entry_time", "0")) or "0")
        except (TypeError, ValueError):
            return 0.0

    entries: list[tuple[str, dict[str, str]]] = []

    log_keys = ops.keys_scan("trade:log:*", count=10_000, page_size=500)
    for key in log_keys:
        h = ops.hash_get(key)
        if not h:
            continue
        trade_id = key.split("trade:log:", 1)[1] if "trade:log:" in key else key
        h = dict(h)
        h["status"] = "closed"
        entries.append((trade_id, h))

    pending_keys = ops.keys_scan("trade:pending:*", count=10_000, page_size=500)
    for key in pending_keys:
        h = ops.hash_get(key)
        if not h:
            continue
        trade_id = h.get("trade_id", key)
        h = dict(h)
        h["status"] = "open"
        entries.append((trade_id, h))

    entries.sort(key=_ts, reverse=True)
    entries = entries[:capped_limit]
    trades: list[dict[str, Any]] = []
    for trade_id, h in entries:
        item = dict(h)
        item["trade_id"] = trade_id
        trades.append(item)
    return {"count": len(trades), "source": "redis", "trades": trades}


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
