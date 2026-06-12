"""HL market-data assembly — order book, candles, recent trades.

Pure market-data builders lifted from routes/hyperliquid.py. Each function reads
Redis streams (via the injected RedisOperations) and/or the HL REST Info client
(HLRemoteInfo), returning the dict shapes the terminal snapshot assembles into
typed response models. Redis/IO failures are swallowed locally so the terminal
degrades gracefully rather than 500-ing.

Dependencies are injected as parameters (RedisOperations | None, HLRemoteInfo) —
this module never imports dashboard_api.deps providers, keeping it DI-friendly and
testable in isolation (same convention as services/hl/_safe.py).
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from dashboard_api.hl_remote_info import HLRemoteInfo
from dashboard_api.services.hl._safe import safe_float, safe_int
from redis_layer.keys import hl_closed_candles, hl_stream
from redis_layer.operations import RedisOperations

# REST response cache TTL per timeframe (seconds); aligns with one candle interval
_CACHE_TTL = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}


def stream_entries(
    ops: RedisOperations | None, key: str, count: int
) -> list[tuple[str, dict[str, Any]]]:
    """Latest `count` entries (newest-first) of a Redis stream, [] on any failure."""
    if ops is None:
        return []
    try:
        return ops.stream_rev_range(key, count=count)
    except Exception:
        return []


def _candles_cache_key(symbol: str, timeframe: str) -> str:
    return f"hl:candles_cache:{symbol}:{timeframe}"


def _read_candles_cache(ops: RedisOperations | None, symbol: str, timeframe: str) -> list[dict[str, Any]] | None:
    if ops is None:
        return None
    try:
        raw = ops.string_get(_candles_cache_key(symbol, timeframe))
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return None


def _write_candles_cache(
    ops: RedisOperations | None,
    symbol: str,
    timeframe: str,
    candles: list[dict[str, Any]],
) -> None:
    if ops is None or not candles:
        return
    ttl = _CACHE_TTL.get(timeframe, 60)
    try:
        ops.string_set(_candles_cache_key(symbol, timeframe), json.dumps(candles), ttl=ttl)
    except Exception:
        pass


def _load_closed_candles(
    ops: RedisOperations | None, symbol: str, timeframe: str, limit: int
) -> list[dict[str, Any]]:
    """Read closed bars from the per-timeframe sorted set (newest-first rank query)."""
    if ops is None:
        return []
    try:
        members = ops.sorted_set_rev_range_by_rank(
            hl_closed_candles(symbol, timeframe), 0, limit - 1, withscores=False
        )
    except Exception:
        return []
    seen_ts: set[int] = set()
    candles: list[dict[str, Any]] = []
    for raw in members:
        try:
            candle = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        ts = candle.get("time")
        if ts is None or ts in seen_ts:
            continue
        seen_ts.add(ts)
        candles.append(candle)
    candles.sort(key=lambda c: c["time"])
    return candles


def load_candles(
    symbol: str,
    timeframe: str,
    limit: int,
    ops: RedisOperations | None,
    remote: HLRemoteInfo,
) -> list[dict[str, Any]]:
    """OHLCV candles for a timeframe.

    The closed-bar sorted set holds the freshest bars (including the live-updating
    current bar) but is shallow for slow timeframes — 15m grows one bar per 15min.
    When it can't fill `limit`, REST history (cached one bar-interval) is merged
    underneath; local bars win on timestamp conflicts. The event stream is not
    used — it is flooded with in-progress updates and unreliable for history.
    """
    candles = _load_closed_candles(ops, symbol, timeframe, limit)
    if len(candles) >= limit:
        return candles

    history = _read_candles_cache(ops, symbol, timeframe)
    if history is None:
        history = remote.fetch_candles(symbol, timeframe, limit)
        _write_candles_cache(ops, symbol, timeframe, history)
    if not history:
        return candles

    by_ts = {c["time"]: c for c in history}
    by_ts.update({c["time"]: c for c in candles})
    merged = sorted(by_ts.values(), key=lambda c: c["time"])
    return merged[-limit:]


def _normalize_book_side(levels: list[Any]) -> list[dict[str, float]]:
    normalized: list[dict[str, float]] = []
    for level in levels[:12]:
        if not isinstance(level, list) or len(level) < 2:
            continue
        price = safe_float(level[0])
        size = safe_float(level[1])
        if price is None or size is None:
            continue
        normalized.append({"price": price, "size": size, "total": size})
    return normalized


def load_order_book(
    ops: RedisOperations | None,
    symbol: str,
    remote: HLRemoteInfo,
) -> dict[str, Any]:
    """L2 order book; prefers REST so price/book match the exchange, else Redis stream."""
    # Prefer REST so order book and price match the exchange (e.g. app.hyperliquid.xyz)
    rest_book = remote.fetch_order_book(symbol)
    if rest_book is not None:
        return rest_book
    entries = stream_entries(ops, hl_stream(symbol, "l2book"), count=1)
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
    return {
        "bids": _normalize_book_side(bids),
        "asks": _normalize_book_side(asks),
        "spread": spread,
        "spreadBps": spread_bps,
        "lastUpdated": safe_int(fields.get("exchange_ts")),
    }


def load_recent_trades(
    ops: RedisOperations | None, symbol: str, limit: int = 20
) -> list[dict[str, Any]]:
    """Recent trade prints for the symbol (newest-first)."""
    trades: list[dict[str, Any]] = []
    for _, fields in stream_entries(ops, hl_stream(symbol, "trade"), count=limit):
        price = safe_float(fields.get("price"))
        size = safe_float(fields.get("qty"))
        if price is None or size is None:
            continue
        trades.append(
            {
                "id": fields.get("trade_id") or str(uuid.uuid4()),
                "price": price,
                "size": size,
                "side": str(fields.get("side", "")).lower() or "buy",
                "timestamp": safe_int(fields.get("exchange_ts")) or int(time.time() * 1000),
            }
        )
    return trades
