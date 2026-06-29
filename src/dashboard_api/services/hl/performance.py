"""HL daily performance accounting.

Live Hyperliquid fills/funding are normalized into the same shape paper mode
estimates use, so the dashboard can switch from estimated to exchange-sourced
accounting without changing the UI contract.
"""

from __future__ import annotations

import json
from datetime import date as Date
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from config.app_timezone import trading_day_bounds as _shared_trading_day_bounds
from dashboard_api.models.hl_performance_models import HLDailyPerformanceResponse
from dashboard_api.services.hl._safe import safe_float
from redis_layer.operations import RedisOperations
from storage import hl_fills_repo
from storage.database import DatabaseManager

# AMSTERDAM_TZ kept for callers that still reference it directly (e.g. parse_date
# and any external consumers of this module).  New code should use
# config.app_timezone.display_tz() / trading_day_bounds() instead.
AMSTERDAM_TZ = "Europe/Amsterdam"
_BPS = 10_000.0
_DEFAULT_ENTRY_FEE_BPS = 2.5
_DEFAULT_EXIT_FEE_BPS = 2.5

_hl_db_instance: DatabaseManager | None = None
_hl_db_path: str = "data/hl_trading.db"


def get_hl_db() -> DatabaseManager | None:
    """Return the HL fills database, swallowing init failures for dashboard safety."""
    global _hl_db_instance
    try:
        if _hl_db_instance is None:
            _hl_db_instance = DatabaseManager(_hl_db_path)
            hl_fills_repo.initialize(_hl_db_instance)
        return _hl_db_instance
    except Exception:
        return None


def normalize_exchange_fill(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Hyperliquid user fill payload.

    Hyperliquid's `fee` is authoritative and includes optional `builderFee`.
    A negative fee represents a rebate, so net PnL subtracting a negative fee
    correctly increases PnL.
    """
    gross = _float(payload.get("closedPnl"))
    fee = _float(payload.get("fee"))
    builder_fee = _float(payload.get("builderFee"))
    crossed = bool(payload.get("crossed"))
    return {
        "source": "exchange",
        "symbol": str(payload.get("coin") or ""),
        "entry_ts": _int(payload.get("time")),
        "exit_ts": _int(payload.get("time")),
        "entry_px": _float(payload.get("px")),
        "exit_px": _float(payload.get("px")),
        "size": _float(payload.get("sz")),
        "side": _side_from_exchange(payload),
        "gross_pnl_usd": gross,
        "fee_usd": fee,
        "builder_fee_usd": builder_fee,
        "funding_usd": 0.0,
        "net_pnl_usd": gross - fee,
        "fee_token": str(payload.get("feeToken") or ""),
        "exchange_tid": str(payload.get("tid") or ""),
        "exchange_oid": str(payload.get("oid") or ""),
        "exchange_hash": str(payload.get("hash") or ""),
        "crossed": crossed,
        "liquidity_role": "taker" if crossed else "maker",
        "raw_payload_json": json.dumps(payload, sort_keys=True),
    }


def normalize_exchange_funding(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a Hyperliquid funding payload, preserving exchange sign."""
    funding = _float(payload.get("usdc"))
    return {
        "source": "exchange",
        "symbol": str(payload.get("coin") or ""),
        "entry_ts": _int(payload.get("time")),
        "exit_ts": _int(payload.get("time")),
        "entry_px": None,
        "exit_px": None,
        "size": _float(payload.get("szi")),
        "side": "long" if _float(payload.get("szi")) >= 0 else "short",
        "gross_pnl_usd": 0.0,
        "fee_usd": 0.0,
        "builder_fee_usd": 0.0,
        "funding_usd": funding,
        "net_pnl_usd": funding,
        "funding_rate": _float(payload.get("fundingRate")),
        "raw_payload_json": json.dumps(payload, sort_keys=True),
    }


def get_daily_performance(
    ops: RedisOperations | None,
    requested_date: str | None,
    *,
    limit: int = 100,
) -> HLDailyPerformanceResponse:
    day = parse_date(requested_date)
    start_ms, end_ms = amsterdam_day_bounds(day)
    rows = _merged_rows(ops, start_ms, end_ms)
    trades = [_trade_from_row(row) for row in rows]
    trades.sort(key=lambda trade: int(trade["exitTs"] or trade["entryTs"]), reverse=True)
    # Summarize the WHOLE day before truncating — the list shows the newest
    # rows, but the topline must never silently drop the morning's trades.
    summary = _summary(trades)
    trades = trades[:limit]
    return HLDailyPerformanceResponse.model_validate(
        {
            "date": day.isoformat(),
            "timezone": AMSTERDAM_TZ,
            "dayStartMs": start_ms,
            "dayEndMs": end_ms,
            "summary": summary,
            "trades": trades,
        }
    )


def _merged_rows(
    ops: RedisOperations | None,
    start_ms: int,
    end_ms: int,
) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for row in _redis_rows(ops, start_ms, end_ms):
        by_id[str(row["trade_id"])] = row
    db = get_hl_db()
    if db is not None:
        try:
            for row in hl_fills_repo.get_hl_fills(db, since_ts=start_ms, limit=10_000):
                tid = str(row.get("trade_id") or "")
                if tid and tid not in by_id and _row_ts(row) < end_ms:
                    by_id[tid] = row
        except Exception:
            pass
    return list(by_id.values())


def _redis_rows(
    ops: RedisOperations | None,
    start_ms: int,
    end_ms: int,
) -> list[dict[str, Any]]:
    if ops is None:
        return []
    try:
        keys = ops.keys_scan("hl:trade_log:*", count=2000, page_size=200)
    except Exception:
        return []
    rows: list[dict[str, Any]] = []
    for key in keys:
        data = ops.hash_get(key) or {}
        if not data:
            continue
        data = dict(data)
        data.setdefault("trade_id", key.removeprefix("hl:trade_log:"))
        ts = _row_ts(data)
        if start_ms <= ts < end_ms:
            rows.append(data)
    return rows


def _trade_from_row(row: dict[str, Any]) -> dict[str, Any]:
    trade_id = str(row.get("trade_id") or row.get("exchange_tid") or "")
    entry_ts = _row_entry_ts(row)
    exit_ts = _optional_int(row.get("exit_ts")) or _optional_int(row.get("exitTs"))
    entry_px = _float(row.get("fill_px", row.get("entry_px")))
    exit_px = _optional_float(row.get("exit_px")) or _optional_float(row.get("exit_vwap_px"))
    size = _float(row.get("size"))
    side = _side_from_row(row)
    gross = _optional_float(row.get("gross_pnl_usd"))
    if gross is None and exit_px is not None:
        gross = _signed_pnl(side, entry_px, exit_px, size)
    if gross is None:
        gross = _optional_float(row.get("pnl_usd")) or 0.0
    if gross == 0.0:
        gross = _tranche_gross_from_r(row, entry_px, size)
    fee = _optional_float(row.get("fee_usd"))
    if fee is None:
        fee = _estimated_fees(entry_px, exit_px, size)
    builder_fee = _optional_float(row.get("builder_fee_usd")) or 0.0
    funding = _optional_float(row.get("funding_usd")) or 0.0
    net = _optional_float(row.get("net_pnl_usd"))
    if net is None:
        net = gross - fee + funding
    source = _source(row, estimated_fallback=row.get("fee_usd") is None)
    status = _status(exit_ts, exit_px, row)
    legs = _legs(source, entry_ts, entry_px, exit_ts, exit_px, size, gross, fee, funding, net)
    return {
        "tradeId": trade_id,
        "symbol": str(row.get("symbol") or "?"),
        "side": side,
        "status": status,
        "entryTs": entry_ts,
        "entryPx": entry_px,
        "size": size,
        "setupId": row.get("setup_id") or None,
        "exitTs": exit_ts,
        "exitPx": exit_px,
        "exitReason": row.get("exit_reason") or row.get("flatten_reason") or None,
        "grossPnlUsd": gross,
        "feeUsd": fee,
        "builderFeeUsd": builder_fee,
        "fundingUsd": funding,
        "netPnlUsd": net,
        "realizedR": _optional_float(row.get("realized_r")),
        "source": source,
        "legs": legs,
    }


def _legs(
    source: str,
    entry_ts: int,
    entry_px: float,
    exit_ts: int | None,
    exit_px: float | None,
    size: float,
    gross: float,
    fee: float,
    funding: float,
    net: float,
) -> list[dict[str, Any]]:
    entry_fee = fee / 2.0 if exit_ts is not None else fee
    legs = [
        {
            "kind": "entry",
            "label": "Entry",
            "ts": entry_ts,
            "px": entry_px,
            "size": size,
            "grossPnlUsd": 0.0,
            "feeUsd": entry_fee,
            "fundingUsd": 0.0,
            "netPnlUsd": -entry_fee,
            "source": source,
        }
    ]
    if exit_ts is not None and exit_px is not None:
        exit_fee = fee - entry_fee
        legs.append(
            {
                "kind": "exit",
                "label": "Exit",
                "ts": exit_ts,
                "px": exit_px,
                "size": size,
                "grossPnlUsd": gross,
                "feeUsd": exit_fee,
                "fundingUsd": funding,
                "netPnlUsd": gross - exit_fee + funding,
                "source": source,
            }
        )
    return legs


def _status(exit_ts: int | None, exit_px: float | None, row: dict[str, Any]) -> str:
    """closed = full exit data; incomplete = claims an exit (exit_reason) but
    lacks exit_ts/exit_px so its PnL is unknowable; open = no exit at all."""
    if exit_ts is not None and exit_px is not None:
        return "closed"
    if row.get("exit_reason"):
        return "incomplete"
    return "open"


def _summary(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Money and W/L cover CLOSED trades only; open/incomplete rows surface as
    counts so an entry fee on a live position never reads as a day loss."""
    closed = [t for t in trades if t["status"] == "closed"]
    sources = {trade["source"] for trade in trades}
    source = "mixed" if len(sources) > 1 else (next(iter(sources)) if sources else "estimated")
    return {
        "netPnlUsd": sum(float(t["netPnlUsd"]) for t in closed),
        "grossPnlUsd": sum(float(t["grossPnlUsd"]) for t in closed),
        "totalFeesUsd": sum(float(t["feeUsd"]) for t in closed),
        "builderFeesUsd": sum(float(t["builderFeeUsd"]) for t in closed),
        "fundingUsd": sum(float(t["fundingUsd"]) for t in closed),
        "trades": len(closed),
        "wins": sum(1 for t in closed if float(t["netPnlUsd"]) > 0),
        "losses": sum(1 for t in closed if float(t["netPnlUsd"]) < 0),
        "grossWins": sum(1 for t in closed if float(t["grossPnlUsd"]) > 0),
        "grossLosses": sum(1 for t in closed if float(t["grossPnlUsd"]) < 0),
        "openTrades": sum(1 for t in trades if t["status"] == "open"),
        "incompleteTrades": sum(1 for t in trades if t["status"] == "incomplete"),
        "source": source,
    }


def parse_date(value: str | None) -> Date:
    """Parse an ISO date, defaulting to today in Amsterdam (shared with daily_analysis)."""
    if value:
        return Date.fromisoformat(value)
    return datetime.now(ZoneInfo(AMSTERDAM_TZ)).date()


def amsterdam_day_bounds(day: Date) -> tuple[int, int]:
    """[start_ms, end_ms) epoch-ms bounds of one Amsterdam calendar day.

    Delegates to the shared ``config.app_timezone.trading_day_bounds`` helper
    (ADR-006) so this module and all cap/reset sites use the same boundary.
    The function name is kept for backward compatibility.
    """
    return _shared_trading_day_bounds(day)


def _row_ts(row: dict[str, Any]) -> int:
    return (
        _optional_int(row.get("exit_ts"))
        or _optional_int(row.get("exitTs"))
        or _row_entry_ts(row)
    )


def _row_entry_ts(row: dict[str, Any]) -> int:
    raw = row.get("filled_ts", row.get("ts", row.get("entry_ts", row.get("entryTs"))))
    if raw is None:
        return 0
    value = _float(raw)
    return int(value * 1000) if value < 1e12 else int(value)


def _estimated_fees(entry_px: float, exit_px: float | None, size: float) -> float:
    """Entry-side estimate, plus the exit side only once an exit price exists —
    an open position has not paid its exit fee yet."""
    entry_fee = abs(entry_px * size) * _DEFAULT_ENTRY_FEE_BPS / _BPS
    if exit_px is None:
        return entry_fee
    return entry_fee + abs(exit_px * size) * _DEFAULT_EXIT_FEE_BPS / _BPS


def _tranche_gross_from_r(row: dict[str, Any], entry_px: float, size: float) -> float:
    """A scale-out trade can close its runner exactly at entry (price-flat final
    exit) while earlier TP tranches banked profit. The log's realized_r already
    blends all tranches, so R x stop-distance x size recovers the gross that the
    entry-vs-exit price difference cannot see. Returns 0.0 when unrecoverable."""
    realized_r = _optional_float(row.get("realized_r"))
    stop_px = _optional_float(row.get("stop_loss_px"))
    if not realized_r or not stop_px or stop_px <= 0:
        return 0.0
    return realized_r * abs(entry_px - stop_px) * size


def _signed_pnl(side: str, entry_px: float, exit_px: float, size: float) -> float:
    if side == "short":
        return (entry_px - exit_px) * size
    return (exit_px - entry_px) * size


def _side_from_exchange(payload: dict[str, Any]) -> str:
    direction = str(payload.get("dir") or "").lower()
    if "short" in direction:
        return "short"
    return "long"


def _side_from_row(row: dict[str, Any]) -> str:
    side = str(row.get("side") or "").lower()
    if side in {"short", "sell", "a"}:
        return "short"
    return "long"


def _source(row: dict[str, Any], *, estimated_fallback: bool) -> str:
    raw = str(row.get("accounting_source") or row.get("source") or "").lower()
    if raw in {"exchange", "estimated", "mixed"}:
        return raw
    return "estimated" if estimated_fallback else "exchange"


def _optional_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float:
    parsed = _optional_float(value)
    return parsed if parsed is not None else 0.0


def _optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int:
    parsed = _optional_int(value)
    return parsed if parsed is not None else 0
