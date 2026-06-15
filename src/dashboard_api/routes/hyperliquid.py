"""Hyperliquid dashboard routes — thin handlers over typed services.

Data feeds are aligned with the official Hyperliquid API:
  https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint

- Mark / Oracle / order book / VWAP: REST Info endpoint
  - allMids (Retrieve mids for all coins) — fallback display price when l2Book unavailable
  - l2Book (L2 book snapshot) — order book + mid; preferred so terminal matches app.hyperliquid.xyz
- Candles: REST candleSnapshot (req: coin, interval, startTime, endTime); response t,o,h,l,c,v
- Config: config/hyperliquid.yaml → mainnet_api (https://api.hyperliquid.xyz/info), testnet flag

Business logic lives in dashboard_api.services.hl.* (terminal snapshot, order book,
fills, manual orders, system status). Each handler parses the request, calls a
service, and returns a typed Pydantic response model.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from dashboard_api.deps import (
    get_clock_ms,
    get_hl_remote_info,
    get_hl_symbol_source,
    get_redis_ops,
)
from dashboard_api.hl_remote_info import HLRemoteInfo
from dashboard_api.models.hl_account_models import (
    HLAccountResponse,
    HLFillsResponse,
    HLFillsSummary,
    HLOpenOrder,
    HLOpenOrdersResponse,
)
from dashboard_api.models.hl_intent_models import (
    HLIntentAck,
    HLIntentHandle,
    HLPartialCloseRequest,
    HLStopIntentRequest,
    HLTargetIntentRequest,
)
from dashboard_api.models.hl_daily_analysis_models import HLDailyAnalysisResponse
from dashboard_api.models.hl_journal_models import (
    JournalSummary,
    RiskContributionResponse,
    ScorecardResponse,
)
from dashboard_api.models.hl_market_models import HLCandleResponse
from dashboard_api.models.hl_performance_models import HLDailyPerformanceResponse
from dashboard_api.models.hl_request_models import HLOrderRequest
from dashboard_api.models.hl_terminal_models import (
    HLEventLogResponse,
    HLMetaResponse,
    HLSnapshotResponse,
    HLStatusResponse,
)
from dashboard_api.services.hl import (
    daily_analysis,
    fills,
    journal_service,
    manual_intents,
    manual_orders,
    order_book,
    performance,
    risk_contribution_service,
    scorecard_service,
    status,
    terminal,
)
from dashboard_api.services.hl.terminal import DEFAULT_TIMEFRAMES, ensure_symbol
from domain.manual_intent import ManualIntentAction
from redis_layer.operations import RedisOperations
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG
from risk.hl_kill_switch import HLKillSwitch

router = APIRouter()


@router.get("/hl/bootstrap", response_model=HLSnapshotResponse)
def get_hl_bootstrap(
    symbol: str | None = Query(default=None),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> HLSnapshotResponse:
    return terminal.build_snapshot(ensure_symbol(symbol, symbols), ops, symbols, remote, now_ms)


@router.get("/hl/market/{symbol}/candles", response_model=HLCandleResponse)
def get_hl_market_candles(
    symbol: str,
    timeframe: str = Query(default="1m", pattern="^(1m|5m|15m|1h)$"),
    limit: int = Query(default=2000, ge=10, le=5000),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> HLCandleResponse:
    normalized = ensure_symbol(symbol, symbols)
    candles = order_book.load_candles(normalized, timeframe, limit, ops, remote)
    return HLCandleResponse.model_validate(
        {
            "symbol": normalized,
            "timeframe": timeframe,
            "candles": candles,
            "count": len(candles),
            "lastUpdated": now_ms,
        }
    )


@router.get("/hl/account", response_model=HLAccountResponse)
def get_hl_account(
    symbol: str | None = Query(default=None),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> HLAccountResponse:
    snapshot = terminal.build_snapshot(ensure_symbol(symbol, symbols), ops, symbols, remote, now_ms)
    return HLAccountResponse.model_validate(
        {
            "account": snapshot.account,
            "position": snapshot.position,
            "systemStatus": snapshot.systemStatus,
        }
    )


@router.get("/hl/open-orders", response_model=HLOpenOrdersResponse)
def get_hl_open_orders(
    symbol: str | None = Query(default=None),
    symbols: list[str] = Depends(get_hl_symbol_source),
) -> HLOpenOrdersResponse:
    normalized = ensure_symbol(symbol, symbols) if symbol else None
    orders = manual_orders.open_orders(normalized)
    return HLOpenOrdersResponse.model_validate({"orders": orders, "count": len(orders)})


@router.get("/hl/event-log", response_model=HLEventLogResponse)
def get_hl_event_log(
    symbol: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> HLEventLogResponse:
    snapshot = terminal.build_snapshot(ensure_symbol(symbol, symbols), ops, symbols, remote, now_ms)
    events = snapshot.eventLog[:limit]
    return HLEventLogResponse.model_validate({"events": events, "count": len(events)})


@router.post("/hl/orders", response_model=HLOpenOrder)
def create_hl_order(
    order: HLOrderRequest,
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
    now_ms: int = Depends(get_clock_ms),
) -> HLOpenOrder:
    symbol = ensure_symbol(order.symbol, symbols)
    snapshot = terminal.build_snapshot(symbol, ops, symbols, remote, now_ms)
    return manual_orders.create_order(
        order,
        symbol=symbol,
        market_price=snapshot.topBar.price,
        halted=snapshot.systemStatus.halted,
        halt_warning=snapshot.systemStatus.warning,
        now_ms=now_ms,
    )


@router.post("/hl/orders/{order_id}/cancel", response_model=HLOpenOrder)
def cancel_hl_order(
    order_id: str,
    now_ms: int = Depends(get_clock_ms),
) -> HLOpenOrder:
    return manual_orders.cancel_order(order_id, now_ms)


@router.get("/hl/status", response_model=HLStatusResponse)
def get_hl_status(
    symbol: str | None = Query(default=None),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    now_ms: int = Depends(get_clock_ms),
) -> HLStatusResponse:
    """System status: halted/active, circuit breaker, feed latency."""
    sym = ensure_symbol(symbol, symbols) if symbol else symbols[0]
    feature_snapshot = status.latest_feature_snapshot(ops, sym)
    return status.build_system_status(ops, feature_snapshot, now_ms)


@router.get("/hl/meta", response_model=HLMetaResponse)
def get_hl_meta(
    symbols: list[str] = Depends(get_hl_symbol_source),
) -> HLMetaResponse:
    """Asset metadata: tracked symbols, supported timeframes, config."""
    return HLMetaResponse.model_validate(
        {
            "symbols": list(symbols),
            "timeframes": list(DEFAULT_TIMEFRAMES),
            "paperMode": True,
            "liveModeEnabled": False,
        }
    )


@router.get("/hl/fills", response_model=HLFillsResponse)
def get_hl_fills(
    since_ts: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    ops: RedisOperations | None = Depends(get_redis_ops),
) -> HLFillsResponse:
    """Paginated HL fills: merges SQLite (when available) with Redis hl:trade_log:* (paper)."""
    return fills.get_fills(ops, since_ts, limit)


@router.get("/hl/fills/summary", response_model=HLFillsSummary)
def get_hl_fills_summary(
    since_ts: int | None = Query(default=None),
    ops: RedisOperations | None = Depends(get_redis_ops),
) -> HLFillsSummary:
    """Aggregate HL fill stats from merged DB + Redis hl:trade_log (matches terminal paper fills)."""
    return fills.get_fills_summary(ops, since_ts)


@router.get("/hl/performance/day", response_model=HLDailyPerformanceResponse)
def get_hl_daily_performance(
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(default=100, ge=1, le=1000),
    ops: RedisOperations | None = Depends(get_redis_ops),
) -> HLDailyPerformanceResponse:
    """Amsterdam-day HL performance with fee/funding-aware accounting."""
    return performance.get_daily_performance(ops, date, limit=limit)


@router.get("/hl/journal/summary", response_model=JournalSummary)
def get_hl_journal_summary(
    since_ts: int | None = Query(default=None),
) -> JournalSummary:
    """Per-setup and per-regime R-expectancy (MAE/MFE) from the SQLite trade journal."""
    return journal_service.get_summary(fills.get_hl_db(), since_ts)


@router.get("/hl/scorecard", response_model=ScorecardResponse)
def get_hl_scorecard(
    since_ts: int | None = Query(default=None, ge=0),
    variant: str = Query(default="live", pattern=r"^(live|shadow_trail|all)$"),
) -> ScorecardResponse:
    """4-pillar strategy scorecard per (setup_id, regime) from the SQLite journal.

    variant 'live' (paper-execution arm, default) | 'shadow_trail' | 'all'.
    Fail-safe: missing DB or query error -> empty rows, HTTP 200.
    """
    return scorecard_service.get_scorecard(fills.get_hl_db(), since_ts, variant)


@router.get("/hl/risk-contribution", response_model=RiskContributionResponse)
def get_hl_risk_contribution(
    since_ts: int | None = Query(default=None, ge=0),
    variant: str = Query(default="live", pattern=r"^(live|shadow_trail|all)$"),
    ops: RedisOperations | None = Depends(get_redis_ops),
) -> RiskContributionResponse:
    """Per-symbol risk-contribution view (M3.3): weight / vol / risk% / VaR$ / LIQ DIST.

    Reads open positions from Redis and per-setup metrics from the SQLite journal.
    Fail-safe: missing DB or any error → empty rows, HTTP 200.
    Read-only: never mutates trading state or calls the executor.
    """
    return risk_contribution_service.get_risk_contribution(
        fills.get_hl_db(), ops, since_ts, variant
    )


@router.get("/hl/daily-analysis", response_model=HLDailyAnalysisResponse)
def get_hl_daily_analysis(
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ops: RedisOperations | None = Depends(get_redis_ops),
) -> HLDailyAnalysisResponse:
    """End-of-day trade analysis for one Amsterdam day.

    Returns the frozen 23:55 snapshot when one exists (past days), else recomputes
    live from SQLite + Redis (today, or any un-snapshotted day). Fail-safe: missing
    sources yield an all-zero analysis, HTTP 200.
    """
    return daily_analysis.get_daily_analysis(
        ops, fills.get_hl_db(), date, now_ms=int(time.time() * 1000)
    )


# --- Manual position intents (Phase 3 Slice C) -------------------------------
#
# Thin handlers: each writes ONE intent to hl:manual_intent:{symbol} and returns
# the pending handle; the executor consumes, validates via HLRiskLimits, applies,
# and acks. NEVER routed through manual_orders (the process-local fake book).


def _require_ops(ops: RedisOperations | None) -> RedisOperations:
    if ops is None:
        raise HTTPException(status_code=500, detail="redis_unavailable")
    return ops


@router.post("/hl/positions/{symbol}/close", response_model=HLIntentHandle)
def close_hl_position(
    symbol: str,
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    now_ms: int = Depends(get_clock_ms),
) -> HLIntentHandle:
    handle = manual_intents.submit_intent(
        _require_ops(ops), ensure_symbol(symbol, symbols), ManualIntentAction.CLOSE, now_ms
    )
    return HLIntentHandle.model_validate(handle)


@router.post("/hl/positions/{symbol}/close-partial", response_model=HLIntentHandle)
def close_hl_position_partial(
    symbol: str,
    body: HLPartialCloseRequest,
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    now_ms: int = Depends(get_clock_ms),
) -> HLIntentHandle:
    is_full_close = body.pct >= 1.0
    handle = manual_intents.submit_intent(
        _require_ops(ops),
        ensure_symbol(symbol, symbols),
        ManualIntentAction.CLOSE if is_full_close else ManualIntentAction.PARTIAL_CLOSE,
        now_ms,
        pct=0.0 if is_full_close else body.pct,
    )
    return HLIntentHandle.model_validate(handle)


@router.post("/hl/positions/{symbol}/stop", response_model=HLIntentHandle)
def adjust_hl_position_stop(
    symbol: str,
    body: HLStopIntentRequest,
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    now_ms: int = Depends(get_clock_ms),
) -> HLIntentHandle:
    handle = manual_intents.submit_intent(
        _require_ops(ops),
        ensure_symbol(symbol, symbols),
        ManualIntentAction.STOP_BREAKEVEN if body.breakeven else ManualIntentAction.ADJUST_STOP,
        now_ms,
        stop_px=body.stopPx or 0.0,
    )
    return HLIntentHandle.model_validate(handle)


@router.post("/hl/positions/{symbol}/target", response_model=HLIntentHandle)
def adjust_hl_position_target(
    symbol: str,
    body: HLTargetIntentRequest,
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    now_ms: int = Depends(get_clock_ms),
) -> HLIntentHandle:
    handle = manual_intents.submit_intent(
        _require_ops(ops),
        ensure_symbol(symbol, symbols),
        ManualIntentAction.ADJUST_TARGET,
        now_ms,
        target_px=body.targetPx,
    )
    return HLIntentHandle.model_validate(handle)


@router.get("/hl/positions/{symbol}/intent-ack", response_model=HLIntentAck)
def get_hl_intent_ack(
    symbol: str,
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
) -> HLIntentAck:
    ack = manual_intents.read_ack(_require_ops(ops), ensure_symbol(symbol, symbols))
    return HLIntentAck.model_validate(ack)


class HLResetHaltResponse(BaseModel):
    ok: bool
    reason: str | None = None


@router.post("/hl/reset-halt", response_model=HLResetHaltResponse)
def reset_hl_halt(
    ops: RedisOperations | None = Depends(get_redis_ops),
) -> JSONResponse:
    """Clear hl:kill_switch + hl:circuit_breaker:state so trading can resume.

    Mirrors scripts/reset_hl_trading_halt.py: HLKillSwitch.deactivate() then
    HLCircuitBreaker.reset(). Both helpers swallow internal Redis errors; any
    exception that bubbles up here indicates a programming or dependency fault
    and yields HTTP 500.
    """
    if ops is None:
        return JSONResponse(
            status_code=500,
            content={"ok": False, "reason": "redis_unavailable"},
        )
    try:
        HLKillSwitch(ops).deactivate()
        HLCircuitBreaker(ops, DEFAULT_HL_RISK_CONFIG).reset()
    except Exception as exc:  # noqa: BLE001 — surface any failure to the operator
        return JSONResponse(
            status_code=500,
            content={"ok": False, "reason": str(exc)},
        )
    return JSONResponse(
        status_code=200,
        content={"ok": True, "reason": None},
    )


@router.get("/hl/stream")
async def hl_stream_snapshot(
    request: Request,
    symbol: str | None = Query(default=None),
    ops: RedisOperations | None = Depends(get_redis_ops),
    symbols: list[str] = Depends(get_hl_symbol_source),
    remote: HLRemoteInfo = Depends(get_hl_remote_info),
) -> StreamingResponse:
    normalized = ensure_symbol(symbol, symbols)

    async def event_generator() -> Any:
        while True:
            if await request.is_disconnected():
                break
            now_ms = int(time.time() * 1000)
            payload = terminal.build_snapshot(normalized, ops, symbols, remote, now_ms).model_dump_json()
            yield f"event: snapshot\ndata: {payload}\n\n"
            await asyncio.sleep(1.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
