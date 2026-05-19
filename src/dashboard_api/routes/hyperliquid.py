"""Hyperliquid dashboard routes — normalized terminal contracts and manual paper ticket flow.

Data feeds are aligned with the official Hyperliquid API:
  https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint

- Mark / Oracle / order book / VWAP: REST Info endpoint
  - allMids (Retrieve mids for all coins) — fallback display price when l2Book unavailable
  - l2Book (L2 book snapshot) — order book + mid; preferred so terminal matches app.hyperliquid.xyz
- Candles: REST candleSnapshot (req: coin, interval, startTime, endTime); response t,o,h,l,c,v
- Config: config/hyperliquid.yaml → mainnet_api (https://api.hyperliquid.xyz/info), testnet flag
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections import defaultdict
from pathlib import Path
from threading import Lock
from typing import Any, Literal

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from dashboard_api.deps import get_redis_ops
from redis_layer.keys import (
    hl_circuit_breaker_state,
    hl_features,
    hl_kill_switch,
    hl_kill_switch_reason,
    hl_monitoring_metrics,
    hl_signals,
    hl_stream,
    hl_trade_log,
    system_data_stale,
)
from redis_layer.operations import RedisOperations
from storage import hl_fills_repo
from storage.database import DatabaseManager
from venues.hyperliquid.config import HLConfig, load_hl_config

router = APIRouter()

_DEFAULT_SYMBOLS = ["BTC", "ETH"]
_DEFAULT_TIMEFRAMES = ["1m", "5m", "15m", "1h"]
# HL terminal status uses feature snapshot freshness, not system:data_stale (Polymarket pipeline).
# Redis persists across container restarts; poly staleness was incorrectly halting the HL UI.
HL_FEATURE_STALE_MS = 120_000
# Signal age (seconds) above which the terminal shows a stale-signal hint.
HL_STALE_SIGNAL_AGE_SEC = 120.0
_TIMEFRAME_TO_MS = {
    "1m": 60_000,
    "5m": 5 * 60_000,
    "15m": 15 * 60_000,
    "1h": 60 * 60_000,
}
_MANUAL_ORDERS: dict[str, dict[str, Any]] = {}
_MANUAL_ORDERS_LOCK = Lock()


class HLOrderRequest(BaseModel):
    symbol: str
    side: Literal["buy", "sell"]
    orderType: Literal["market", "limit"]
    size: float = Field(gt=0)
    leverage: float = Field(default=1.0, gt=0)
    mode: Literal["paper", "live"] = "paper"
    limitPrice: float | None = Field(default=None, gt=0)


def _hl_config_paths() -> list[Path]:
    """Paths to try for hyperliquid.yaml (cwd-relative and project-root from this file)."""
    here = Path(__file__).resolve()
    # dashboard_api/routes/hyperliquid.py -> project root = here.parent.parent.parent
    project_root = here.parent.parent.parent
    return [
        Path("config/hyperliquid.yaml"),
        project_root / "config" / "hyperliquid.yaml",
    ]


def _load_hl_config_safe() -> HLConfig | None:
    for path in _hl_config_paths():
        try:
            if path.exists():
                return load_hl_config(str(path))
        except Exception:
            continue
    return None


def _get_redis_ops() -> RedisOperations | None:
    return get_redis_ops()


def _safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _safe_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _safe_json(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _stream_entries(ops: RedisOperations | None, key: str, count: int) -> list[tuple[str, dict[str, Any]]]:
    if ops is None:
        return []
    try:
        return ops.stream_rev_range(key, count=count)
    except Exception:
        return []


def _load_symbols() -> list[str]:
    cfg = _load_hl_config_safe()
    if cfg and cfg.symbols:
        return [symbol.upper() for symbol in cfg.symbols]
    return list(_DEFAULT_SYMBOLS)


def _ensure_symbol(symbol: str | None) -> str:
    symbols = _load_symbols()
    if not symbol:
        return symbols[0]
    normalized = symbol.upper()
    if normalized not in symbols:
        raise HTTPException(status_code=404, detail=f"Unsupported Hyperliquid symbol {normalized!r}")
    return normalized


def _latest_feature_snapshot(ops: RedisOperations | None, symbol: str) -> dict[str, Any]:
    if ops is None:
        return {}
    try:
        return _safe_json(ops.string_get(hl_features(symbol)))
    except Exception:
        return {}


def _hl_feed_stale(feature_snapshot: dict[str, Any], now_ms: int) -> bool:
    """True if HL feature snapshot is missing or older than HL_FEATURE_STALE_MS."""
    updated = _safe_int(feature_snapshot.get("updated_ts_ms"))
    if updated is None:
        return True
    return (now_ms - updated) > HL_FEATURE_STALE_MS


def _load_candles(symbol: str, timeframe: str, limit: int, ops: RedisOperations | None = None) -> list[dict[str, Any]]:
    active_ops = ops or _get_redis_ops()
    candles: list[dict[str, Any]] = []
    for _, fields in reversed(_stream_entries(active_ops, hl_stream(symbol, "candle"), count=max(limit * 8, 64))):
        if fields.get("timeframe") != timeframe:
            continue
        exchange_ts = _safe_int(fields.get("exchange_ts"))
        open_px = _safe_float(fields.get("open"))
        high_px = _safe_float(fields.get("high"))
        low_px = _safe_float(fields.get("low"))
        close_px = _safe_float(fields.get("close"))
        volume = _safe_float(fields.get("volume")) or 0.0
        if None in (exchange_ts, open_px, high_px, low_px, close_px):
            continue
        candles.append(
            {
                "time": exchange_ts,
                "open": open_px,
                "high": high_px,
                "low": low_px,
                "close": close_px,
                "volume": volume,
            }
        )
    candles = candles[-limit:]
    if len(candles) >= min(limit, 20):
        return candles

    remote_candles = _fetch_remote_candles(symbol, timeframe, limit)
    return remote_candles or candles


def _fetch_remote_candles(symbol: str, timeframe: str, limit: int) -> list[dict[str, Any]]:
    """Fetch candles from Info API candleSnapshot. Docs: Candle snapshot (type=candleSnapshot, req: coin, interval, startTime, endTime). Response: list of {t,o,h,l,c,v,s,i,n,T}."""
    cfg = _load_hl_config_safe()
    if cfg is None:
        return []

    interval_ms = _TIMEFRAME_TO_MS.get(timeframe)
    if interval_ms is None:
        return []

    end_time = int(time.time() * 1000)
    start_time = end_time - (interval_ms * limit)

    try:
        response = requests.post(
            cfg.api_url,
            json={
                "type": "candleSnapshot",
                "req": {
                    "coin": symbol,
                    "interval": timeframe,
                    "startTime": start_time,
                    "endTime": end_time,
                },
            },
            headers=_HL_INFO_HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError):
        return []

    if not isinstance(payload, list):
        return []

    candles: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        exchange_ts = _safe_int(item.get("t"))
        open_px = _safe_float(item.get("o"))
        high_px = _safe_float(item.get("h"))
        low_px = _safe_float(item.get("l"))
        close_px = _safe_float(item.get("c"))
        volume = _safe_float(item.get("v")) or 0.0
        if None in (exchange_ts, open_px, high_px, low_px, close_px):
            continue
        candles.append(
            {
                "time": exchange_ts,
                "open": open_px,
                "high": high_px,
                "low": low_px,
                "close": close_px,
                "volume": volume,
            }
        )

    return candles[-limit:]


# Request headers required by Hyperliquid Info API (Content-Type: application/json)
_HL_INFO_HEADERS = {"Content-Type": "application/json"}


def _fetch_remote_mid(symbol: str) -> float | None:
    """Fetch mid from Info API allMids. Docs: Retrieve mids for all coins (type=allMids)."""
    cfg = _load_hl_config_safe()
    if cfg is None:
        return None
    try:
        response = requests.post(
            cfg.api_url,
            json={"type": "allMids"},
            headers=_HL_INFO_HEADERS,
            timeout=5,
        )
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError):
        return None
    if isinstance(data, dict) and symbol in data:
        return _safe_float(data[symbol])
    return None


def _fetch_remote_order_book(symbol: str) -> dict[str, Any] | None:
    """Fetch L2 from Info API l2Book. Docs: L2 book snapshot (type=l2Book, coin). Response: levels[0]=bids, levels[1]=asks, px/sz/n."""
    cfg = _load_hl_config_safe()
    if cfg is None:
        return None
    try:
        response = requests.post(
            cfg.api_url,
            json={"type": "l2Book", "coin": symbol},
            headers=_HL_INFO_HEADERS,
            timeout=5,
        )
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    levels = data.get("levels") or [[], []]
    # Hyperliquid REST: levels[0]=bids, levels[1]=asks; each item { "px": str, "sz": str, "n": int }
    def from_rest(side: list) -> list[list[float]]:
        out: list[list[float]] = []
        for item in (side or [])[:12]:
            if isinstance(item, dict):
                px = _safe_float(item.get("px"))
                sz = _safe_float(item.get("sz"))
                if px is not None and sz is not None:
                    out.append([px, sz])
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                px, sz = _safe_float(item[0]), _safe_float(item[1])
                if px is not None and sz is not None:
                    out.append([px, sz])
        return out
    bids = from_rest(levels[0] if isinstance(levels, (list, tuple)) and len(levels) > 0 else [])
    asks = from_rest(levels[1] if isinstance(levels, (list, tuple)) and len(levels) > 1 else [])
    best_bid = bids[0][0] if bids else None
    best_ask = asks[0][0] if asks else None
    spread = (best_ask - best_bid) if best_bid is not None and best_ask is not None else None
    spread_bps = ((spread / best_bid) * 10_000) if spread is not None and best_bid else None

    def _normalize_side(lev: list[list[float]]) -> list[dict[str, float]]:
        return [{"price": p, "size": s, "total": s} for p, s in lev]

    return {
        "bids": _normalize_side(bids),
        "asks": _normalize_side(asks),
        "spread": spread,
        "spreadBps": spread_bps,
        "lastUpdated": _safe_int(data.get("time")) or int(time.time() * 1000),
    }


def _load_order_book(ops: RedisOperations | None, symbol: str) -> dict[str, Any]:
    # Prefer REST so order book and price match the exchange (e.g. app.hyperliquid.xyz)
    rest_book = _fetch_remote_order_book(symbol)
    if rest_book is not None:
        return rest_book
    entries = _stream_entries(ops, hl_stream(symbol, "l2book"), count=1)
    if not entries:
        return {"bids": [], "asks": [], "spread": None, "spreadBps": None, "lastUpdated": None}
    fields = entries[0][1]
    try:
        bids = json.loads(fields.get("bids", "[]"))
        asks = json.loads(fields.get("asks", "[]"))
    except json.JSONDecodeError:
        bids, asks = [], []
    best_bid = bids[0][0] if bids else None
    best_ask = asks[0][0] if asks else None
    spread = (best_ask - best_bid) if best_bid is not None and best_ask is not None else None
    spread_bps = ((spread / best_bid) * 10_000) if spread is not None and best_bid else None

    def _normalize_side(levels: list[Any]) -> list[dict[str, float]]:
        normalized: list[dict[str, float]] = []
        for level in levels[:12]:
            if not isinstance(level, list) or len(level) < 2:
                continue
            price = _safe_float(level[0])
            size = _safe_float(level[1])
            if price is None or size is None:
                continue
            normalized.append({"price": price, "size": size, "total": size})
        return normalized

    return {
        "bids": _normalize_side(bids),
        "asks": _normalize_side(asks),
        "spread": spread,
        "spreadBps": spread_bps,
        "lastUpdated": _safe_int(fields.get("exchange_ts")),
    }


def _load_recent_trades(ops: RedisOperations | None, symbol: str, limit: int = 20) -> list[dict[str, Any]]:
    trades: list[dict[str, Any]] = []
    for _, fields in _stream_entries(ops, hl_stream(symbol, "trade"), count=limit):
        price = _safe_float(fields.get("price"))
        size = _safe_float(fields.get("qty"))
        if price is None or size is None:
            continue
        trades.append(
            {
                "id": fields.get("trade_id") or str(uuid.uuid4()),
                "price": price,
                "size": size,
                "side": str(fields.get("side", "")).lower() or "buy",
                "timestamp": _safe_int(fields.get("exchange_ts")) or int(time.time() * 1000),
            }
        )
    return trades


def _latest_signal(ops: RedisOperations | None, symbol: str, feature_snapshot: dict[str, Any]) -> dict[str, Any]:
    entry = _stream_entries(ops, hl_signals(symbol), count=1)
    fields = entry[0][1] if entry else {}
    updated_ts = feature_snapshot.get("updated_ts_ms")
    now_ms = int(time.time() * 1000)
    metrics = _load_monitoring_metrics(ops)
    return {
        "setupId": fields.get("setup_id"),
        "side": str(fields.get("side", "")).lower() if fields.get("side") else None,
        "confidence": _safe_float(fields.get("confidence")),
        "signalAgeSec": ((now_ms - int(fields.get("exchange_ts"))) / 1000.0) if fields and fields.get("exchange_ts") else None,
        "feedLatencyMs": (now_ms - int(updated_ts)) if updated_ts is not None else None,
        "riskState": "halted" if _is_halted(ops, feature_snapshot) else "ready",
        "executionStatus": "monitoring",
        "regime": "trend" if _safe_float(feature_snapshot.get("adx_1m")) and (_safe_float(feature_snapshot.get("adx_1m")) or 0) > 25 else "range",
        "metrics": {
            "spreadBps": _safe_float(feature_snapshot.get("spread_bps")),
            "l2Imbalance": _safe_float(feature_snapshot.get("l2_imbalance")),
            "riskUtilizationPct": _derive_risk_utilization(metrics),
            "executionQueue": 0,
        },
    }


def _filled_ts_to_ms(raw: Any) -> int:
    if raw is None or raw == "":
        return 0
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0
    if v < 1e12:
        return int(v * 1000)
    return int(v)


def _redis_hash_to_hl_fill_row(key: str, data: dict[str, Any]) -> dict[str, Any] | None:
    trade_id = (data.get("trade_id") or "").strip() or key.removeprefix("hl:trade_log:")
    sym = (data.get("symbol") or "").strip()
    fill_px = _safe_float(data.get("fill_px"))
    size = _safe_float(data.get("size"))
    if not trade_id or not sym or fill_px is None or size is None:
        return None
    conf = _safe_float(data.get("confidence"))
    if conf is None:
        conf = 0.0
    slip = _safe_float(data.get("slippage_bps"))
    if slip is None:
        slip = 0.0
    ex_ts = _safe_int(data.get("exchange_ts"))
    if ex_ts is None:
        ex_ts = 0
    cap = _safe_float(data.get("capital_usd"))
    if cap is None:
        cap = 0.0
    fts_raw = data.get("filled_ts")
    ts = _filled_ts_to_ms(fts_raw)
    try:
        fts_f = float(fts_raw) if fts_raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        fts_f = 0.0
    created_at = fts_f if fts_f and fts_f < 1e12 else (ts / 1000.0)
    return {
        "id": None,
        "trade_id": trade_id,
        "ts": ts,
        "symbol": sym,
        "side": str(data.get("side") or "").upper(),
        "size": float(size),
        "fill_px": float(fill_px),
        "slippage_bps": float(slip),
        "setup_id": str(data.get("setup_id") or ""),
        "confidence": float(conf),
        "exchange_ts": int(ex_ts),
        "capital_usd": float(cap),
        "pnl_usd": _safe_float(data.get("pnl_usd")),
        "created_at": float(created_at),
        "pre_trade_context": data.get("pre_trade_context"),
        "pre_trade_score": _safe_float(data.get("pre_trade_score")),
        "pre_trade_blocked": int(data.get("pre_trade_blocked") or 0),
        "pre_trade_block_reason": data.get("pre_trade_block_reason"),
    }


def _hl_fills_rows_from_redis(ops: RedisOperations | None) -> list[dict[str, Any]]:
    if ops is None:
        return []
    try:
        keys = ops.keys_scan("hl:trade_log:*", count=2000, page_size=200)
    except Exception:
        return []
    rows: list[dict[str, Any]] = []
    for key in keys:
        data = ops.hash_get(key)
        if not data:
            continue
        row = _redis_hash_to_hl_fill_row(key, data)
        if row is not None:
            rows.append(row)
    return rows


def _merge_hl_fill_rows(
    db_rows: list[dict[str, Any]],
    redis_rows: list[dict[str, Any]],
    since_ts: int | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Union by trade_id; database row wins on conflict (authoritative when both exist)."""
    by_id: dict[str, dict[str, Any]] = {}
    for row in redis_rows:
        tid = row.get("trade_id")
        if isinstance(tid, str) and tid:
            by_id[tid] = row
    for row in db_rows:
        tid = row.get("trade_id")
        if isinstance(tid, str) and tid:
            by_id[tid] = row
    merged = list(by_id.values())
    if since_ts is not None:
        merged = [r for r in merged if int(r.get("ts") or 0) >= since_ts]
    merged.sort(key=lambda r: int(r.get("ts") or 0), reverse=True)
    return merged[:limit]


def _hl_performance_summary_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {
            "total_fills": 0,
            "avg_slippage_bps": None,
            "total_pnl_usd": None,
            "by_symbol": [],
            "by_setup": [],
        }
    slips = [float(r["slippage_bps"]) for r in rows if r.get("slippage_bps") is not None]
    avg_slip = sum(slips) / len(slips) if slips else None
    pnls = [float(r["pnl_usd"]) for r in rows if r.get("pnl_usd") is not None]
    total_pnl = sum(pnls) if pnls else None

    sym_acc: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"fills": 0, "slip_sum": 0.0, "slip_n": 0, "pnl_sum": 0.0, "pnl_n": 0}
    )
    setup_acc: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"fills": 0, "slip_sum": 0.0, "slip_n": 0, "pnl_sum": 0.0, "pnl_n": 0}
    )
    for r in rows:
        sym = str(r.get("symbol") or "?")
        su = str(r.get("setup_id") or "?")
        for _, bucket in ((sym, sym_acc[sym]), (su, setup_acc[su])):
            bucket["fills"] += 1
            sb = r.get("slippage_bps")
            if sb is not None:
                bucket["slip_sum"] += float(sb)
                bucket["slip_n"] += 1
            pu = r.get("pnl_usd")
            if pu is not None:
                bucket["pnl_sum"] += float(pu)
                bucket["pnl_n"] += 1

    def _rollup(acc: dict[str, dict[str, Any]], key_name: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for key, b in sorted(acc.items()):
            n = b["fills"]
            avg_s = (b["slip_sum"] / b["slip_n"]) if b["slip_n"] else None
            pnl_total = b["pnl_sum"] if b["pnl_n"] else None
            out.append(
                {
                    key_name: key,
                    "fills": n,
                    "avg_slip": avg_s,
                    "pnl": pnl_total,
                }
            )
        return out

    by_symbol = _rollup(sym_acc, "symbol")
    by_setup = _rollup(setup_acc, "setup_id")
    return {
        "total_fills": len(rows),
        "avg_slippage_bps": avg_slip,
        "total_pnl_usd": total_pnl,
        "by_symbol": by_symbol,
        "by_setup": by_setup,
    }


def _scan_hl_trade_logs(
    ops: RedisOperations | None, symbol: str, limit: int = 25
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Single SCAN of hl:trade_log:* — trades for symbol + per-symbol fill counts."""
    if ops is None:
        return [], {}
    try:
        keys = ops.keys_scan("hl:trade_log:*", count=500, page_size=200)
    except Exception:
        return [], {}
    trades: list[dict[str, Any]] = []
    fill_counts: dict[str, int] = {}
    for key in keys:
        data = ops.hash_get(key)
        if not data:
            continue
        sym = data.get("symbol")
        if sym:
            fill_counts[sym] = fill_counts.get(sym, 0) + 1
        if sym != symbol:
            continue
        timestamp = _safe_float(data.get("filled_ts")) or (_safe_float(data.get("exchange_ts")) or 0.0) / 1000.0
        fill_px = _safe_float(data.get("fill_px"))
        size = _safe_float(data.get("size"))
        if fill_px is None or size is None:
            continue
        trades.append(
            {
                "tradeId": data.get("trade_id", key.removeprefix("hl:trade_log:")),
                "symbol": symbol,
                "side": str(data.get("side", "")).lower() or "buy",
                "size": size,
                "fillPrice": fill_px,
                "slippageBps": _safe_float(data.get("slippage_bps")),
                "setupId": data.get("setup_id"),
                "confidence": _safe_float(data.get("confidence")),
                "timestamp": int(timestamp * 1000),
            }
        )
    trades.sort(key=lambda item: item["timestamp"], reverse=True)
    return trades[:limit], fill_counts


def _load_trade_logs(ops: RedisOperations | None, symbol: str, limit: int = 25) -> list[dict[str, Any]]:
    trades, _ = _scan_hl_trade_logs(ops, symbol, limit)
    return trades


def _terminal_hints(
    symbol: str,
    trades: list[dict[str, Any]],
    signals: dict[str, Any],
    metrics: dict[str, str],
    fill_counts: dict[str, int],
) -> list[dict[str, Any]]:
    hints: list[dict[str, Any]] = []
    fills_total = _safe_int(metrics.get("fills_total")) or 0
    if fills_total > 0 and not trades:
        others = {s: c for s, c in fill_counts.items() if s and s != symbol and c > 0}
        if others:
            syms = sorted(others.keys())
            hints.append(
                {
                    "kind": "fills_on_other_symbols",
                    "symbols": syms,
                    "counts": others,
                    "message": (
                        f"Paper fills are logged for {', '.join(syms)} — switch symbol above to view "
                        "position and chart markers."
                    ),
                }
            )
    feed_ms = signals.get("feedLatencyMs")
    if feed_ms is not None and float(feed_ms) > float(HL_FEATURE_STALE_MS):
        hints.append(
            {
                "kind": "stale_features",
                "feedLatencyMs": int(float(feed_ms)),
                "message": (
                    f"HL feature snapshot is about {float(feed_ms) / 1000.0:.0f}s stale — confirm run_hl.py "
                    "is running and the pipeline WebSocket is connected."
                ),
            }
        )

    age = signals.get("signalAgeSec")
    if age is not None and float(age) > HL_STALE_SIGNAL_AGE_SEC:
        feed_f = float(feed_ms) if feed_ms is not None else None
        features_fresh = feed_f is not None and feed_f <= float(HL_FEATURE_STALE_MS)
        if features_fresh:
            msg = (
                f"Last strategy signal is about {float(age):.0f}s old (hl:signals). "
                "If no setup fired, that is normal while the feature feed still updates."
            )
        else:
            msg = (
                f"Last strategy signal is about {float(age):.0f}s old — confirm run_hl.py is running with "
                "TA/strategies and hl:features is updating."
            )
        hints.append(
            {
                "kind": "stale_signal",
                "signalAgeSec": float(age),
                "message": msg,
            }
        )
    return hints


def _current_position(symbol: str, mark_price: float | None, trades: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not trades:
        return None
    latest = trades[0]
    entry_price = latest["fillPrice"]
    side = latest["side"]
    size = latest["size"]
    mark = mark_price or entry_price
    direction = 1 if side in {"buy", "long"} else -1
    unrealized = (mark - entry_price) * size * direction
    notional = abs(mark * size)
    leverage = 1.0
    margin_used = notional / leverage if leverage else notional
    pnl_pct = ((mark - entry_price) / entry_price) * 100.0 * direction if entry_price else 0.0
    return {
        "symbol": symbol,
        "side": "long" if direction > 0 else "short",
        "size": size,
        "entryPrice": entry_price,
        "markPrice": mark,
        "unrealizedPnlUsd": unrealized,
        "unrealizedPnlPct": pnl_pct,
        "marginUsedUsd": margin_used,
        "leverage": leverage,
        "lastUpdated": latest["timestamp"],
        "source": "hl_trade_log",
    }


def _derive_risk_utilization(metrics: dict[str, str]) -> float | None:
    fills = _safe_float(metrics.get("fills_total")) or 0.0
    rejects = _safe_float(metrics.get("rejects_total")) or 0.0
    total = fills + rejects
    if total <= 0:
        return None
    return min(100.0, (rejects / total) * 100.0)


def _load_monitoring_metrics(ops: RedisOperations | None) -> dict[str, str]:
    if ops is None:
        return {}
    try:
        return ops.hash_get(hl_monitoring_metrics())
    except Exception:
        return {}


def _is_halted(ops: RedisOperations | None, feature_snapshot: dict[str, Any]) -> bool:
    """HL automation halted: kill switch or HL feature feed stale (not Polymarket system:data_stale)."""
    now_ms = int(time.time() * 1000)
    if _hl_feed_stale(feature_snapshot, now_ms):
        return True
    if ops is None:
        return False
    try:
        return ops.string_get(hl_kill_switch()) == "1"
    except Exception:
        return True


def _hl_halt_warning(
    kill_switch: bool,
    kill_reason: str | None,
    stale: bool,
    circuit_breaker: dict[str, Any],
) -> str | None:
    """Human-readable halt banner text; enriches generic executor kill reason with CB trip_reason."""
    base = kill_reason or ("Hyperliquid feature feed is stale" if stale else None)
    if not kill_switch or not kill_reason or kill_reason != "circuit_breaker_tripped":
        return base
    detail = str(circuit_breaker.get("trip_reason") or "").strip()
    if not detail:
        return base
    return f"{kill_reason} ({detail})"


def _system_status(ops: RedisOperations | None, feature_snapshot: dict[str, Any]) -> dict[str, Any]:
    metrics = _load_monitoring_metrics(ops)
    poly_stale = False
    kill_switch = False
    kill_reason = None
    circuit_breaker = {}
    if ops is not None:
        try:
            poly_stale = ops.string_get(system_data_stale()) == "1"
            kill_switch = ops.string_get(hl_kill_switch()) == "1"
            kill_reason = ops.string_get(hl_kill_switch_reason())
            circuit_breaker = ops.hash_get(hl_circuit_breaker_state())
        except Exception:
            poly_stale = True
    updated_ts = _safe_int(feature_snapshot.get("updated_ts_ms"))
    now_ms = int(time.time() * 1000)
    hl_feed_stale = _hl_feed_stale(feature_snapshot, now_ms)
    stale = hl_feed_stale
    return {
        "automationStatus": "halted" if stale or kill_switch else "active",
        "paperMode": True,
        "liveModeEnabled": False,
        "stale": stale,
        "hlFeedStale": hl_feed_stale,
        "polyDataStale": poly_stale,
        "halted": stale or kill_switch,
        "warning": _hl_halt_warning(kill_switch, kill_reason, stale, circuit_breaker),
        "killSwitchActive": kill_switch,
        "circuitBreaker": {
            "active": bool(circuit_breaker.get("tripped_at")),
            "reason": circuit_breaker.get("trip_reason"),
            "consecutiveRejects": _safe_int(circuit_breaker.get("consecutive_rejects")) or 0,
        },
        "metrics": {
            "signalsTotal": _safe_int(metrics.get("signals_total")) or 0,
            "fillsTotal": _safe_int(metrics.get("fills_total")) or 0,
            "rejectsTotal": _safe_int(metrics.get("rejects_total")) or 0,
            "feedLatencyMs": (now_ms - updated_ts) if updated_ts is not None else None,
        },
    }


def _top_bar(
    symbol: str,
    feature_snapshot: dict[str, Any],
    candles_1m: list[dict[str, Any]],
    system_status: dict[str, Any],
    display_price: float | None = None,
) -> dict[str, Any]:
    price = display_price if display_price is not None else _safe_float(feature_snapshot.get("mark_px"))
    if price is None and candles_1m:
        price = candles_1m[-1]["close"]
    high_24h = max((candle["high"] for candle in candles_1m), default=None)
    low_24h = min((candle["low"] for candle in candles_1m), default=None)
    volume_24h = sum(candle["volume"] for candle in candles_1m)
    open_24h = candles_1m[0]["open"] if candles_1m else None
    change_pct = ((price - open_24h) / open_24h * 100.0) if price is not None and open_24h else None
    change_usd = (price - open_24h) if price is not None and open_24h else None
    return {
        "symbol": symbol,
        "price": price,
        "oraclePrice": _safe_float(feature_snapshot.get("oracle_px")),
        "change24hPct": change_pct,
        "change24hUsd": change_usd,
        "high24h": high_24h,
        "low24h": low_24h,
        "volume24h": volume_24h or None,
        "openInterest": _safe_float(feature_snapshot.get("open_interest")),
        "fundingRate": _safe_float(feature_snapshot.get("funding_rate")),
        "mode": "paper",
        "automationStatus": system_status["automationStatus"],
    }


def _manual_orders(symbol: str | None = None) -> list[dict[str, Any]]:
    with _MANUAL_ORDERS_LOCK:
        orders = list(_MANUAL_ORDERS.values())
    if symbol:
        orders = [order for order in orders if order["symbol"] == symbol]
    orders.sort(key=lambda order: order["updatedAt"], reverse=True)
    return orders


def _event_log(
    symbol: str,
    signals: dict[str, Any],
    trades: list[dict[str, Any]],
    system_status: dict[str, Any],
    manual_orders: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    if signals.get("setupId"):
        events.append(
            {
                "id": f"signal-{symbol}-{signals['setupId']}",
                "timestamp": int(time.time() * 1000) - int((signals.get("signalAgeSec") or 0) * 1000),
                "kind": "signal",
                "level": "info",
                "title": f"{signals.get('side', 'neutral').upper()} signal",
                "detail": signals.get("setupId"),
                "status": signals.get("riskState"),
            }
        )
    for trade in trades[:8]:
        events.append(
            {
                "id": trade["tradeId"],
                "timestamp": trade["timestamp"],
                "kind": "fill",
                "level": "success",
                "title": f"{trade['side'].upper()} fill",
                "detail": f"{trade['size']:.4f} @ {trade['fillPrice']:.2f}",
                "status": trade.get("setupId"),
            }
        )
    for order in manual_orders[:8]:
        events.append(
            {
                "id": order["orderId"],
                "timestamp": order["updatedAt"],
                "kind": "order",
                "level": "warn" if order["status"] == "rejected" else "info",
                "title": f"{order['side'].upper()} {order['orderType']}",
                "detail": f"{order['size']:.4f} {order['symbol']}",
                "status": order["status"],
            }
        )
    if system_status["warning"]:
        events.append(
            {
                "id": f"system-{symbol}",
                "timestamp": int(time.time() * 1000),
                "kind": "system",
                "level": "error",
                "title": "System halt",
                "detail": system_status["warning"],
                "status": system_status["automationStatus"],
            }
        )
    events.sort(key=lambda item: item["timestamp"], reverse=True)
    return events[:20]


def _chart_markers(trades: list[dict[str, Any]], manual_orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    markers: list[dict[str, Any]] = []
    for trade in trades[:20]:
        markers.append(
            {
                "id": trade["tradeId"],
                "time": trade["timestamp"],
                "label": trade["side"].upper(),
                "text": f"{trade['size']:.4f} @ {trade['fillPrice']:.2f}",
                "color": "#00c853" if trade["side"] in {"buy", "long"} else "#ff5252",
            }
        )
    for order in manual_orders[:20]:
        if order["status"] != "filled":
            continue
        markers.append(
            {
                "id": order["orderId"],
                "time": order["updatedAt"],
                "label": f"M-{order['side'].upper()}",
                "text": f"{order['size']:.4f} @ {order['executedPrice']:.2f}",
                "color": "#3b82f6",
            }
        )
    markers.sort(key=lambda item: item["time"])
    return markers


def _account(symbol: str, position: dict[str, Any] | None, system_status: dict[str, Any], trades: list[dict[str, Any]]) -> dict[str, Any]:
    equity = 10_000.0
    realized = 0.0
    if position is not None:
        equity += position["unrealizedPnlUsd"]
    if trades:
        realized = sum(0.0 for _ in trades)
    margin_used = position["marginUsedUsd"] if position else 0.0
    return {
        "symbol": symbol,
        "paperMode": system_status["paperMode"],
        "liveModeEnabled": system_status["liveModeEnabled"],
        "equityUsd": equity,
        "availableUsd": equity - margin_used,
        "marginUsedUsd": margin_used,
        "unrealizedPnlUsd": position["unrealizedPnlUsd"] if position else 0.0,
        "realizedPnlUsd": realized,
        "openPositionCount": 1 if position else 0,
        "killSwitchActive": system_status["killSwitchActive"],
        "automationStatus": system_status["automationStatus"],
    }


def _build_snapshot(symbol: str) -> dict[str, Any]:
    ops = _get_redis_ops()
    candles_1m = _load_candles(symbol, "1m", limit=1440, ops=ops)
    feature_snapshot = _latest_feature_snapshot(ops, symbol)
    system_status = _system_status(ops, feature_snapshot)
    order_book = _load_order_book(ops, symbol)
    # Use REST-derived price so display matches exchange (e.g. app.hyperliquid.xyz).
    # Prefer: REST order book mid > REST allMids > oracle_px > mark_px (oracle correct when WS mark wrong).
    rest_mid: float | None = None
    if order_book.get("bids") and order_book.get("asks"):
        rest_mid = (order_book["bids"][0]["price"] + order_book["asks"][0]["price"]) / 2.0
    rest_mid_fallback = _fetch_remote_mid(symbol) if rest_mid is None else None
    oracle_px = _safe_float(feature_snapshot.get("oracle_px"))
    mark_px = _safe_float(feature_snapshot.get("mark_px"))
    display_price = rest_mid if rest_mid is not None else rest_mid_fallback or oracle_px or mark_px
    trades, fill_counts = _scan_hl_trade_logs(ops, symbol, limit=25)
    recent_trades = _load_recent_trades(ops, symbol)
    position = _current_position(symbol, display_price or mark_px, trades)
    signals = _latest_signal(ops, symbol, feature_snapshot)
    metrics = _load_monitoring_metrics(ops)
    terminal_hints = _terminal_hints(symbol, trades, signals, metrics, fill_counts)
    manual_orders = _manual_orders(symbol)
    open_orders = [order for order in manual_orders if order["status"] in {"open", "pending"}]
    event_log = _event_log(symbol, signals, trades, system_status, manual_orders)
    chart_markers = _chart_markers(trades, manual_orders)
    account = _account(symbol, position, system_status, trades)
    return {
        "symbol": symbol,
        "symbols": _load_symbols(),
        "timeframes": list(_DEFAULT_TIMEFRAMES),
        "topBar": _top_bar(symbol, feature_snapshot, candles_1m, system_status, display_price=display_price),
        "market": {
            "symbol": symbol,
            "lastPrice": display_price or (candles_1m[-1]["close"] if candles_1m else None),
            "spreadBps": order_book.get("spreadBps") if order_book.get("spread") is not None else _safe_float(feature_snapshot.get("spread_bps")),
            "l2Imbalance": _safe_float(feature_snapshot.get("l2_imbalance")),
            "vwap1m": display_price if display_price is not None else _safe_float(feature_snapshot.get("vwap_1m")),
            "ema20": _safe_float(feature_snapshot.get("ema20_1m")),
            "ema50": _safe_float(feature_snapshot.get("ema21_1m")),
            "updatedTs": order_book.get("lastUpdated") if rest_mid is not None else _safe_int(feature_snapshot.get("updated_ts_ms")),
        },
        "orderBook": order_book,
        "recentTrades": recent_trades,
        "signals": signals,
        "account": account,
        "position": position,
        "openOrders": open_orders,
        "eventLog": event_log,
        "chartMarkers": chart_markers,
        "systemStatus": system_status,
        "terminalHints": terminal_hints,
    }


@router.get("/hl/bootstrap")
def get_hl_bootstrap(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    return _build_snapshot(_ensure_symbol(symbol))


@router.get("/hl/market/{symbol}/candles")
def get_hl_market_candles(
    symbol: str,
    timeframe: str = Query(default="1m", pattern="^(1m|5m|15m|1h)$"),
    limit: int = Query(default=300, ge=10, le=2000),
) -> dict[str, Any]:
    normalized = _ensure_symbol(symbol)
    candles = _load_candles(normalized, timeframe, limit)
    return {
        "symbol": normalized,
        "timeframe": timeframe,
        "candles": candles,
        "count": len(candles),
        "lastUpdated": int(time.time() * 1000),
    }


@router.get("/hl/account")
def get_hl_account(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    snapshot = _build_snapshot(_ensure_symbol(symbol))
    return {
        "account": snapshot["account"],
        "position": snapshot["position"],
        "systemStatus": snapshot["systemStatus"],
    }


@router.get("/hl/open-orders")
def get_hl_open_orders(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    normalized = _ensure_symbol(symbol) if symbol else None
    orders = [order for order in _manual_orders(normalized) if order["status"] in {"open", "pending"}]
    return {"orders": orders, "count": len(orders)}


@router.get("/hl/event-log")
def get_hl_event_log(
    symbol: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    snapshot = _build_snapshot(_ensure_symbol(symbol))
    events = snapshot["eventLog"][:limit]
    return {"events": events, "count": len(events)}


@router.post("/hl/orders")
def create_hl_order(order: HLOrderRequest) -> dict[str, Any]:
    symbol = _ensure_symbol(order.symbol)
    snapshot = _build_snapshot(symbol)
    now_ms = int(time.time() * 1000)
    market_price = snapshot["topBar"]["price"]
    if order.mode == "live":
        raise HTTPException(status_code=400, detail="Live manual orders are not enabled")
    if snapshot["systemStatus"]["halted"]:
        raise HTTPException(status_code=409, detail=snapshot["systemStatus"]["warning"] or "System halted")
    if order.orderType == "limit" and order.limitPrice is None:
        raise HTTPException(status_code=422, detail="limitPrice is required for limit orders")
    status = "filled" if order.orderType == "market" and market_price is not None else "open"
    executed_price = market_price if status == "filled" else None
    order_record = {
        "orderId": f"manual_{uuid.uuid4().hex[:12]}",
        "symbol": symbol,
        "side": order.side,
        "orderType": order.orderType,
        "size": order.size,
        "leverage": order.leverage,
        "mode": order.mode,
        "limitPrice": order.limitPrice,
        "status": status,
        "createdAt": now_ms,
        "updatedAt": now_ms,
        "executedPrice": executed_price,
        "source": "dashboard_manual",
    }
    with _MANUAL_ORDERS_LOCK:
        _MANUAL_ORDERS[order_record["orderId"]] = order_record
    return order_record


@router.post("/hl/orders/{order_id}/cancel")
def cancel_hl_order(order_id: str) -> dict[str, Any]:
    with _MANUAL_ORDERS_LOCK:
        order = _MANUAL_ORDERS.get(order_id)
        if order is None:
            raise HTTPException(status_code=404, detail=f"Order {order_id!r} not found")
        if order["status"] not in {"open", "pending"}:
            raise HTTPException(status_code=409, detail=f"Order {order_id!r} is already {order['status']}")
        order["status"] = "cancelled"
        order["updatedAt"] = int(time.time() * 1000)
        _MANUAL_ORDERS[order_id] = order
        return order


@router.get("/hl/status")
def get_hl_status(symbol: str | None = Query(default=None)) -> dict[str, Any]:
    """System status: halted/active, circuit breaker, feed latency."""
    ops = _get_redis_ops()
    sym = _ensure_symbol(symbol) if symbol else _load_symbols()[0]
    feature_snapshot = _latest_feature_snapshot(ops, sym)
    return _system_status(ops, feature_snapshot)


@router.get("/hl/meta")
def get_hl_meta() -> dict[str, Any]:
    """Asset metadata: tracked symbols, supported timeframes, config."""
    return {
        "symbols": _load_symbols(),
        "timeframes": list(_DEFAULT_TIMEFRAMES),
        "paperMode": True,
        "liveModeEnabled": False,
    }


_hl_db_instance: DatabaseManager | None = None
_hl_db_path: str = "data/hl_trading.db"


def _get_hl_db() -> DatabaseManager | None:
    """Return a DatabaseManager for the HL fills DB; returns None if unavailable."""
    global _hl_db_instance, _hl_db_path
    try:
        if _hl_db_instance is None:
            _hl_db_instance = DatabaseManager(_hl_db_path)
            hl_fills_repo.initialize(_hl_db_instance)
        return _hl_db_instance
    except Exception:
        return None


@router.get("/hl/fills")
def get_hl_fills(
    since_ts: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
) -> list[dict]:
    """Paginated HL fills: merges SQLite (when available) with Redis hl:trade_log:* (paper)."""
    ops = _get_redis_ops()
    db = _get_hl_db()
    db_rows: list[dict[str, Any]] = []
    if db is not None:
        try:
            db_rows = hl_fills_repo.get_hl_fills(db, since_ts=since_ts, limit=max(limit, 2000))
        except Exception:
            db_rows = []
    redis_rows = _hl_fills_rows_from_redis(ops) if ops else []
    try:
        return _merge_hl_fill_rows(db_rows, redis_rows, since_ts, limit)
    except Exception:
        return []


@router.get("/hl/fills/summary")
def get_hl_fills_summary(
    since_ts: int | None = Query(default=None),
) -> dict:
    """Aggregate HL fill stats from merged DB + Redis hl:trade_log (matches terminal paper fills)."""
    ops = _get_redis_ops()
    db = _get_hl_db()
    db_rows: list[dict[str, Any]] = []
    if db is not None:
        try:
            db_rows = hl_fills_repo.get_hl_fills(db, since_ts=since_ts, limit=10_000)
        except Exception:
            db_rows = []
    redis_rows = _hl_fills_rows_from_redis(ops) if ops else []
    try:
        merged = _merge_hl_fill_rows(db_rows, redis_rows, since_ts, 10_000)
        return _hl_performance_summary_from_rows(merged)
    except Exception:
        return {
            "total_fills": 0,
            "avg_slippage_bps": None,
            "total_pnl_usd": None,
            "by_symbol": [],
            "by_setup": [],
        }


@router.get("/hl/stream")
async def hl_stream_snapshot(request: Request, symbol: str | None = Query(default=None)) -> StreamingResponse:
    normalized = _ensure_symbol(symbol)

    async def event_generator() -> Any:
        while True:
            if await request.is_disconnected():
                break
            payload = json.dumps(_build_snapshot(normalized))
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
