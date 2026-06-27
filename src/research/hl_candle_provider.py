"""Hyperliquid ``candleSnapshot`` provider — RESEARCH-001 Track-B perp-native source (§9).

Research-only: never imported by the live bot/engine. The most *faithful* Track-B
instrument (the real HL BTC perp the bot trades) but the shallowest history (~days–weeks);
a perp-native cross-check on the Binance default. Fetch is **stdlib ``urllib``** only — no
``requests``/SDK, no ``requirements.txt`` edit.

Public info endpoint (no key): ``POST https://api.hyperliquid.xyz/info`` with body
``{"type":"candleSnapshot","req":{"coin","interval","startTime","endTime"}}``. A row is a
dict ``{"t":openMs,"T":closeMs,"o","h","l","c","v","n":nTrades}`` with ``t`` in epoch
**milliseconds**. ``OHLCCandleSource`` owns pagination + caching; this module exposes one
page-fetch + the row→``Candle`` mapper (one concept per file). Mirrors the backtest
``HLDataSource`` so the Track-B path reuses the proven HL fetch shape.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable

from domain.events import Candle
from domain.types import Timeframe

NAME = "hl-candle"
MAX_BARS = 4500  # HL caps ~5000 bars/call; stay under it with margin
_INFO_URL = "https://api.hyperliquid.xyz/info"
_HTTP_TIMEOUT_SEC = 30

_INTERVAL_MS: dict[str, int] = {
    "1m": 60_000, "5m": 300_000, "15m": 900_000,
    "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000,
}


def interval_ms(interval: str) -> int:
    """Milliseconds per bar for an HL interval string."""
    try:
        return _INTERVAL_MS[interval]
    except KeyError as exc:
        raise ValueError(f"Unsupported HL interval: {interval!r}") from exc


def symbol_for(logical: str) -> str:
    """HL coins are plain (``BTC``/``ETH``) — identity, upper-cased."""
    return logical.upper().strip()


def to_candle(row: dict, symbol: str, interval: str) -> Candle:
    """Map one HL candleSnapshot row to a domain ``Candle`` (timeframe = base M1)."""
    return Candle(
        exchange_ts=int(row["t"]),
        market=symbol,
        timeframe=Timeframe.M1,
        open=float(row["o"]),
        high=float(row["h"]),
        low=float(row["l"]),
        close=float(row["c"]),
        volume=float(row.get("v", 0.0) or 0.0),
        trades=int(row.get("n", 0) or 0),
    )


def fetch_page(
    venue_symbol: str,
    start_ms: int,
    end_ms: int,
    interval: str,
    *,
    post: Callable[[str, bytes], bytes] | None = None,
) -> list:
    """Fetch one ``candleSnapshot`` page (raw dict rows) for ``[start_ms, end_ms)``.

    ``post`` is the single network seam (a ``(url, body) -> bytes`` callable) — tests
    inject a fake to stay offline. Defaults to the stdlib ``urllib`` POST.
    """
    body = json.dumps({
        "type": "candleSnapshot",
        "req": {
            "coin": venue_symbol,
            "interval": interval,
            "startTime": start_ms,
            "endTime": end_ms,
        },
    }).encode("utf-8")
    payload = (post or _http_post)(_INFO_URL, body)
    rows = json.loads(payload.decode("utf-8"))
    return rows if isinstance(rows, list) else []


def _http_post(url: str, body: bytes) -> bytes:
    """Stdlib POST → response bytes (the only place that touches the network)."""
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT_SEC) as resp:  # noqa: S310 — fixed https host
        return resp.read()
