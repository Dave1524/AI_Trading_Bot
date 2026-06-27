"""Binance USD-M futures ``klines`` provider — RESEARCH-001 Track-B default OHLC source (§9).

Research-only: never imported by the live bot/engine. The deepest **free, no-key** 1m
history (years) and — because it is the **USD-M perpetual** (``fapi``), not spot — the
tightest-basis venue proxy for the HL BTC **perp** we actually trade (perp-vs-perp, not
perp-vs-spot). Fetch is **stdlib ``urllib``** only — no ``requests``/SDK and no
``requirements.txt`` edit, so the live runtime is untouched and the research-isolation test
stays green.

Public REST (no key): ``GET https://fapi.binance.com/fapi/v1/klines`` with ``symbol`` /
``interval`` / ``startTime`` / ``endTime`` / ``limit`` (default 500, **max 1500** bars per
request — the caller pages by window). A kline row is the documented 12-element array:
``[openTime, open, high, low, close, volume, closeTime, quoteVol, nTrades, ...]`` with
``openTime`` in epoch **milliseconds** (identical shape to spot klines). ``OHLCCandleSource``
owns pagination + caching; this module exposes one page-fetch + the row→``Candle`` mapper
(one concept per file).
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from urllib.parse import urlencode

from domain.events import Candle
from domain.types import Timeframe

NAME = "binance"
MAX_BARS = 1500  # Binance USD-M futures hard cap per klines request (spot is 1000)
_KLINES_URL = "https://fapi.binance.com/fapi/v1/klines"
_HTTP_TIMEOUT_SEC = 30

_INTERVAL_MS: dict[str, int] = {
    "1m": 60_000, "5m": 300_000, "15m": 900_000,
    "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000,
}


def interval_ms(interval: str) -> int:
    """Milliseconds per bar for a Binance interval string."""
    try:
        return _INTERVAL_MS[interval]
    except KeyError as exc:
        raise ValueError(f"Unsupported Binance interval: {interval!r}") from exc


def symbol_for(logical: str) -> str:
    """Map a logical HL coin (``BTC``) to the Binance USD-M perp pair (``BTCUSDT``)."""
    sym = logical.upper().strip()
    return sym if sym.endswith("USDT") else f"{sym}USDT"


def to_candle(row: list, symbol: str, interval: str) -> Candle:
    """Map one Binance kline array to a domain ``Candle`` (timeframe = base M1).

    ``symbol`` is the LOGICAL coin (``BTC``) so labeled rows stay venue-neutral; the
    timeframe is the base unit ``M1`` (the engine aggregates 5m/15m features).
    """
    return Candle(
        exchange_ts=int(row[0]),
        market=symbol,
        timeframe=Timeframe.M1,
        open=float(row[1]),
        high=float(row[2]),
        low=float(row[3]),
        close=float(row[4]),
        volume=float(row[5]),
        trades=int(row[8]),
    )


def fetch_page(
    venue_symbol: str,
    start_ms: int,
    end_ms: int,
    interval: str,
    *,
    get: Callable[[str], bytes] | None = None,
) -> list:
    """Fetch one ``klines`` page (raw arrays) for ``[start_ms, end_ms)``.

    ``get`` is the single network seam (a ``url -> bytes`` callable) — tests inject a
    fake to stay offline. Defaults to the stdlib ``urllib`` GET.
    """
    query = urlencode({
        "symbol": venue_symbol,
        "interval": interval,
        "startTime": start_ms,
        "endTime": end_ms,
        "limit": MAX_BARS,
    })
    payload = (get or _http_get)(f"{_KLINES_URL}?{query}")
    rows = json.loads(payload.decode("utf-8"))
    return rows if isinstance(rows, list) else []


def _http_get(url: str) -> bytes:
    """Stdlib GET → response bytes (the only place that touches the network)."""
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT_SEC) as resp:  # noqa: S310 — fixed https host
        return resp.read()
