"""BacktestDataSource — the event-feed seam for the strategy backtest harness.

A data source yields domain events (``Candle`` / ``L2Book`` / ``OI``) in ascending
``exchange_ts`` order. The Phase-1 implementation is ``YahooDataSource`` (OHLC
candles only, price-action mode); Phase 2 adds an archive replay source over the
recorded HL event streams (microstructure gates on).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from domain.events import Candle, L2Book, OI


@runtime_checkable
class BacktestDataSource(Protocol):
    """A replayable feed of domain events in ascending ``exchange_ts`` order."""

    def events(self) -> Iterator[Candle | L2Book | OI]:
        """Yield domain events oldest-first (monotonic ``exchange_ts``)."""
        ...
