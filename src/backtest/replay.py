"""Replay engine for Hyperliquid JSONL.gz archives."""
from __future__ import annotations

import gzip
import heapq
import json
import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Union

from domain import Trade, L2Book, Candle, OI

log = logging.getLogger(__name__)

# Stream dir names are the on-disk archive ground truth: the RawWriter writes
# under ``type(event).__name__.lower()`` (src/agents/hl_data_pipeline.py), so the
# directories are ``trade`` / ``l2book`` / ``candle`` / ``oi`` — NOT the exchange
# WS channel names (``trades`` / ``l2Book`` / ``activeAssetCtx``). Priority orders
# same-``exchange_ts`` ties: feature-informing books precede the candle that reads
# them; OI (macro) stays last, matching the original ordering. ``bbo`` is never
# archived (no domain type — normalize maps it to None), so it is intentionally
# absent rather than warned-on for every replayed day.
STREAM_PRIORITY: dict[str, int] = {
    "trade": 0,
    "l2book": 1,
    "candle": 2,
    "oi": 3,
}

STREAM_EVENT_CLASS: dict[str, type] = {
    "trade": Trade,
    "l2book": L2Book,
    "candle": Candle,
    "oi": OI,
}

DomainEvent = Union[Trade, L2Book, Candle, OI]


class ReplayRunner:
    """
    Reads JSONL.gz archives produced by HL-PR-04 and replays events in strict
    exchange_ts ascending order using a heap-based merge across streams.

    File path convention: {data_dir}/{stream}/{symbol}/{YYYY-MM-DD}.jsonl.gz
    """

    def __init__(self, data_dir: str) -> None:
        """
        data_dir: path to the per-stream root (e.g. data/raw/).
        Files expected at: {data_dir}/{stream}/{symbol}/{YYYY-MM-DD}.jsonl.gz
        where {stream} ∈ trade / l2book / candle / oi.
        """
        self.data_dir = data_dir

    def replay(
        self,
        symbols: list[str],
        date_range: tuple[date, date],
        on_event_cb: Callable[[DomainEvent], None],
    ) -> None:
        """
        Merge all streams for each symbol across the date range and emit
        canonical domain events to on_event_cb in strict exchange_ts order.

        Tie-breaking: trade(0) < l2book(1) < candle(2) < oi(3).
        Missing files are skipped with a WARNING log.
        """
        heap: list[tuple] = []
        seq = 0

        for stream, priority in STREAM_PRIORITY.items():
            for symbol in symbols:
                for dt in _date_iter(date_range):
                    events = self._load_stream(stream, symbol, dt)
                    for ev in events:
                        ts = int(ev["exchange_ts"])
                        heapq.heappush(heap, (ts, priority, seq, ev, stream))
                        seq += 1

        while heap:
            _ts, _priority, _seq, ev, stream = heapq.heappop(heap)
            cls = STREAM_EVENT_CLASS.get(stream)
            if cls is None:
                continue
            on_event_cb(cls.model_validate(ev))

    def _load_stream(self, stream: str, symbol: str, dt: date) -> list[dict]:
        """
        Read {data_dir}/{stream}/{symbol}/{dt:%Y-%m-%d}.jsonl.gz.
        Returns [] with a WARNING log if the file is missing.
        Raises on corrupt gzip/JSON (propagates to caller).
        """
        path = Path(self.data_dir) / stream / symbol / f"{dt:%Y-%m-%d}.jsonl.gz"
        if not path.exists():
            log.warning("Replay: missing file %s — skipping", path)
            return []
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]


def _date_iter(date_range: tuple[date, date]):
    """Yield each date from start to end inclusive."""
    start, end = date_range
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)
