"""Hyperliquid Info API REST client — order book, mid, candles.

Wraps the official Info endpoint (https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint):
- `l2Book`: L2 order book snapshot
- `allMids`: mids for all coins
- `candleSnapshot`: OHLCV candles
"""

from __future__ import annotations

import time
from typing import Any

import requests

from venues.hyperliquid.config import HLConfig

_HL_INFO_HEADERS = {"Content-Type": "application/json"}

_TIMEFRAME_TO_MS = {
    "1m": 60_000,
    "5m": 5 * 60_000,
    "15m": 15 * 60_000,
    "1h": 60 * 60_000,
}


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


def _normalize_book_side(levels: list[Any]) -> list[list[float]]:
    out: list[list[float]] = []
    for item in (levels or [])[:12]:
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


def _format_levels(levels: list[list[float]]) -> list[dict[str, float]]:
    return [{"price": p, "size": s, "total": s} for p, s in levels]


class HLRemoteInfo:
    """REST client for Hyperliquid Info API; None config → all methods return empty/None."""

    def __init__(self, config: HLConfig | None) -> None:
        self._config = config

    def fetch_order_book(self, symbol: str) -> dict[str, Any] | None:
        if self._config is None:
            return None
        try:
            response = requests.post(
                self._config.api_url,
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
        bids = _normalize_book_side(levels[0] if isinstance(levels, (list, tuple)) and len(levels) > 0 else [])
        asks = _normalize_book_side(levels[1] if isinstance(levels, (list, tuple)) and len(levels) > 1 else [])
        best_bid = bids[0][0] if bids else None
        best_ask = asks[0][0] if asks else None
        spread = (best_ask - best_bid) if best_bid is not None and best_ask is not None else None
        spread_bps = ((spread / best_bid) * 10_000) if spread is not None and best_bid else None
        return {
            "bids": _format_levels(bids),
            "asks": _format_levels(asks),
            "spread": spread,
            "spreadBps": spread_bps,
            "lastUpdated": _safe_int(data.get("time")) or int(time.time() * 1000),
        }

    def fetch_mid(self, symbol: str) -> float | None:
        if self._config is None:
            return None
        try:
            response = requests.post(
                self._config.api_url,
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

    def fetch_candles(self, symbol: str, timeframe: str, limit: int) -> list[dict[str, Any]]:
        if self._config is None:
            return []
        interval_ms = _TIMEFRAME_TO_MS.get(timeframe)
        if interval_ms is None:
            return []
        end_time = int(time.time() * 1000)
        start_time = end_time - (interval_ms * limit)
        try:
            response = requests.post(
                self._config.api_url,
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
