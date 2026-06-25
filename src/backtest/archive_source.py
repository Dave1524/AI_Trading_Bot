"""ArchiveDataSource — replay the recorded HL event archive as domain events.

The Track-A (faithful microstructure) backtest source: wraps ``ReplayRunner``
(heap-merge across the real on-disk streams ``trade`` / ``l2book`` / ``candle`` /
``oi``) and exposes the ``BacktestDataSource`` seam — ``events()`` yields
``Candle`` / ``L2Book`` / ``OI`` in strict ascending ``exchange_ts`` order,
feeding straight into ``PipelineBacktester.run`` with the microstructure gates
ON (real L2 imbalance + real funding from the recorded OI stream).

``Trade`` events are replayed by the runner but filtered out here: the live
``OnlineFeatureEngine`` ignores them (reserved for future tick features), so
dropping them is behaviourally identical and keeps the yielded stream within the
declared ``Candle | L2Book | OI`` union.

Memory note: L2 is ~15 MB gz/day (~100s MB uncompressed). ``ReplayRunner``
buffers every file into one heap up front, so a wide window can OOM — Phase A
scopes runs to a few days; per-day streaming is a follow-up if needed.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date

from backtest.replay import ReplayRunner
from domain.events import Candle, L2Book, OI

_YIELDED_EVENTS = (Candle, L2Book, OI)


class ArchiveDataSource:
    """Replay a recorded HL archive window as ordered domain events."""

    def __init__(
        self,
        data_dir: str,
        symbols: list[str],
        start_date: date,
        end_date: date,
    ) -> None:
        self._data_dir = data_dir
        self._symbols = list(symbols)
        self._start_date = start_date
        self._end_date = end_date

    def events(self) -> Iterator[Candle | L2Book | OI]:
        """Yield ``Candle`` / ``L2Book`` / ``OI`` oldest-first (monotonic ``exchange_ts``)."""
        buffer: list[Candle | L2Book | OI] = []
        ReplayRunner(self._data_dir).replay(
            self._symbols,
            (self._start_date, self._end_date),
            lambda event: self._collect(buffer, event),
        )
        yield from buffer

    @staticmethod
    def _collect(buffer: list, event: object) -> None:
        """Keep only engine-consumed events; the runner already emits ts-ordered."""
        if isinstance(event, _YIELDED_EVENTS):
            buffer.append(event)
