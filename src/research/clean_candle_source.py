"""S0 conditioning — collapse the WS in-progress candle flood to last-wins.

Research-only (RESEARCH-001 §3 S0, §9): never imported by the live bot/engine.

The live WS feed re-delivers the open 1m candle many times at the same ``exchange_ts``
with evolving OHLCV; ``RawWriter`` persists every copy. Trades are already
trade-id-deduped upstream, but candles are not — replaying them raw double-counts
samples and corrupts the 1m TA. ``condition_events`` collapses each run of
same-``exchange_ts`` candle records (per symbol + timeframe) to the LAST record — the
close-time value — and passes ``Trade`` / ``L2Book`` / ``OI`` through untouched,
preserving the input's ascending ``exchange_ts`` order.

Contiguity assumption: the input is ascending-``exchange_ts`` and flood duplicates for a
given (symbol, timeframe, ts) are contiguous — true for ``ReplayRunner`` output, whose
heap orders same-ts candle records by per-symbol file sequence. Only consecutive
same-key candle runs are collapsed; a non-candle event or a different-key candle flushes
the pending candle, so ordering is never reordered.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from domain.events import OI, Candle, L2Book, Trade
from domain.types import Timeframe

DomainEvent = Candle | L2Book | OI | Trade
_CandleKey = tuple[str, Timeframe, int]


def _candle_key(candle: Candle) -> _CandleKey:
    return (candle.market, candle.timeframe, candle.exchange_ts)


def condition_events(events: Iterable[DomainEvent]) -> Iterator[DomainEvent]:
    """Yield events with same-``exchange_ts`` candle duplicates collapsed to last-wins.

    A candle is superseded by a later candle sharing its (market, timeframe,
    exchange_ts); only the last is emitted, in that position. Any non-candle event, or a
    candle with a different key, first flushes the pending candle — so non-candle events
    and distinct bars keep their original order.
    """
    pending: Candle | None = None

    for event in events:
        if isinstance(event, Candle):
            if pending is not None and _candle_key(pending) == _candle_key(event):
                pending = event  # same bar re-delivered → last-wins
                continue
            if pending is not None:
                yield pending
            pending = event
            continue

        if pending is not None:
            yield pending
            pending = None
        yield event

    if pending is not None:
        yield pending


class CleanCandleSource:
    """Drop-in ``BacktestDataSource`` adapter that applies S0 conditioning.

    Wraps any source exposing ``events()`` (e.g. ``ArchiveDataSource``) and yields the
    same ``Candle | L2Book | OI`` union with the candle flood collapsed — so it slots
    into ``PipelineBacktester`` unchanged.
    """

    def __init__(self, source: object) -> None:
        self._source = source

    def events(self) -> Iterator[DomainEvent]:
        return condition_events(self._source.events())  # type: ignore[attr-defined]
