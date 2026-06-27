"""Provider-pluggable OHLC candle source — RESEARCH-001 Track-B (gates-OFF labels, §9).

Research-only: never imported by the live bot/engine. Yields ascending 1m ``Candle``
events for a symbol over an arbitrary ``[start, end)`` from a low-cost OHLC API, so the
LOCKED label harness (``LabelGenerator``) runs locally — no VPS archive, no L2, no OOM.

Owns the two concerns a provider does not: **pagination** (fixed ``MAX_BARS`` windows so
each window's key is deterministic) and **caching** (raw responses under
``data/research/cache/`` via ``cached_fetch`` — a re-run never re-hits the API). A provider
supplies only the venue specifics: ``MAX_BARS`` / ``interval_ms`` / ``symbol_for`` /
``fetch_page`` (raw page) / ``to_candle`` (row → ``Candle``). Feeds ``LabelGenerator.generate``
unchanged — it consumes any object exposing ``events()``.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Iterator
from pathlib import Path

from domain.events import Candle
from research import binance_provider, hl_candle_provider
from research.ohlc_cache import cached_fetch

_DEFAULT_CACHE_DIR = "data/research/cache"
_PROVIDERS = {
    binance_provider.NAME: binance_provider,
    hl_candle_provider.NAME: hl_candle_provider,
}
_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S")


def parse_date_ms(date_str: str) -> int:
    """Parse ``YYYY-MM-DD`` or ``YYYY-MM-DDTHH:MM:SS`` to epoch milliseconds (UTC)."""
    for fmt in _DATE_FORMATS:
        try:
            parsed = _dt.datetime.strptime(date_str, fmt).replace(tzinfo=_dt.timezone.utc)
            return int(parsed.timestamp() * 1000)
        except ValueError:
            continue
    raise ValueError(f"Unparseable date: {date_str!r} (expected YYYY-MM-DD[THH:MM:SS])")


def resolve_provider(provider: object) -> object:
    """A registered provider name (``binance`` / ``hl-candle``) or an injected provider."""
    if isinstance(provider, str):
        try:
            return _PROVIDERS[provider]
        except KeyError as exc:
            known = ", ".join(sorted(_PROVIDERS))
            raise ValueError(f"Unknown OHLC provider {provider!r} (known: {known})") from exc
    return provider


class OHLCCandleSource:
    """Replay a symbol's OHLC history from a pluggable provider as ``Candle`` events."""

    def __init__(
        self,
        *,
        provider: object,
        symbol: str,
        start: str,
        end: str,
        interval: str = "1m",
        cache_dir: str | Path = _DEFAULT_CACHE_DIR,
    ) -> None:
        self._provider = resolve_provider(provider)
        self._symbol = symbol
        self._start_ms = parse_date_ms(start)
        self._end_ms = parse_date_ms(end)
        self._interval = interval
        self._cache_dir = Path(cache_dir)

    def events(self) -> Iterator[Candle]:
        """Yield deduped ``Candle`` events in ascending ``exchange_ts`` order."""
        merged: dict[int, Candle] = {}
        for raw in self._paged_raw():
            for row in raw:
                candle = self._provider.to_candle(row, self._symbol, self._interval)
                if self._start_ms <= candle.exchange_ts < self._end_ms:
                    merged[candle.exchange_ts] = candle
        for ts in sorted(merged):
            yield merged[ts]

    def _paged_raw(self) -> Iterator[list]:
        """Cached raw provider responses, one per ``MAX_BARS`` window over the range."""
        venue_symbol = self._provider.symbol_for(self._symbol)
        step = self._provider.MAX_BARS * self._provider.interval_ms(self._interval)
        cursor = self._start_ms
        while cursor < self._end_ms:
            window_end = min(cursor + step, self._end_ms)
            yield cached_fetch(
                self._cache_dir,
                self._cache_key(venue_symbol, cursor, window_end),
                self._page_fetcher(venue_symbol, cursor, window_end),
            )
            cursor = window_end

    def _page_fetcher(self, venue_symbol: str, start_ms: int, end_ms: int):
        return lambda: self._provider.fetch_page(
            venue_symbol, start_ms, end_ms, self._interval
        )

    def _cache_key(self, venue_symbol: str, start_ms: int, end_ms: int) -> str:
        name = getattr(self._provider, "NAME", "ohlc")
        return f"{name}_{venue_symbol}_{self._interval}_{start_ms}_{end_ms}"
