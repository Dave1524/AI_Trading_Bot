"""Binance USD-M futures ``klines`` provider — RESEARCH-001 Track-B default OHLC source (§9).

Research-only: never imported by the live bot/engine. The deepest **free, no-key** 1m
history (years) and — because it is the **USD-M perpetual** (``fapi``), not spot — the
tightest-basis venue proxy for the HL BTC **perp** we actually trade (perp-vs-perp, not
perp-vs-spot).

WI-4: the actual kline fetch now lives in the NEUTRAL shared module
``market_data.binance_klines`` so the LIVE regime source and this research provider share
ONE fetch impl (no fork, parity preserved). This module is a thin re-export that keeps the
research-facing surface (``NAME`` / ``MAX_BARS`` / ``interval_ms`` / ``symbol_for`` /
``to_candle`` / ``fetch_page``) unchanged. Fetch is still **stdlib ``urllib``** only — no
``requests``/SDK and no ``requirements.txt`` edit, so the live runtime is untouched and the
research-isolation test stays green (``market_data`` is neutral, not ``research``).
"""

from __future__ import annotations

from collections.abc import Callable

from market_data import binance_klines
from market_data.binance_klines import (
    MAX_BARS,
    NAME,
    _http_get,
    interval_ms,
    symbol_for,
    to_candle,
)

__all__ = [
    "MAX_BARS",
    "NAME",
    "fetch_page",
    "interval_ms",
    "symbol_for",
    "to_candle",
]


def fetch_page(
    venue_symbol: str,
    start_ms: int,
    end_ms: int,
    interval: str,
    *,
    get: Callable[[str], bytes] | None = None,
) -> list:
    """Research page-fetch — delegates to the shared impl, threading THIS module's
    ``_http_get`` as the default network seam so existing tests that monkeypatch
    ``research.binance_provider._http_get`` keep intercepting the network offline.
    An explicit ``get=`` (tests that inject directly) overrides it.
    """
    return binance_klines.fetch_page(
        venue_symbol, start_ms, end_ms, interval, get=get or _http_get
    )
