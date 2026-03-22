"""MarketDataCollector — wires WS client → normalize → dedupe → raw write → Redis Stream.

Deprecated: superseded by HLDataPipelineAgent. Will be removed in Phase 5.
"""

from __future__ import annotations

import asyncio
import logging
import time

from redis_layer.keys import hl_stream, system_data_stale
from redis_layer.operations import RedisOperations
from storage.raw_writer import RawWriter
from venues.hyperliquid.ws_client import HLWebSocketClient

logger = logging.getLogger("polyscalper.market_data.collector")

_STALENESS_THRESHOLD_SEC = 30.0
_STALENESS_CHECK_INTERVAL_SEC = 5.0


class MarketDataCollector:
    """Wires WS client → normalize → dedupe → raw write → Redis Stream publish."""

    def __init__(
        self,
        ws_client: HLWebSocketClient,
        raw_writer: RawWriter,
        redis_ops: RedisOperations,
    ) -> None:
        self._ws_client = ws_client
        self._raw_writer = raw_writer
        self._redis_ops = redis_ops
        self._last_event_ts: float = time.time()
        self._running: bool = False
        self._staleness_task: asyncio.Task | None = None
        self._collector_stale_armed: bool = False

    async def start(self) -> None:
        """Start staleness monitor and connect WS client."""
        self._running = True
        self._staleness_task = asyncio.create_task(self._staleness_loop())
        await self._ws_client.connect()

    async def stop(self) -> None:
        """Stop the collector and disconnect the WS client."""
        self._running = False
        await self._ws_client.disconnect()
        if self._staleness_task is not None:
            self._staleness_task.cancel()

    def _on_message(self, event: object, snapshot: bool = False) -> None:
        """Process one incoming WS event: write to disk and publish to Redis Stream."""
        if event is None:
            return

        self._last_event_ts = time.time()
        if self._collector_stale_armed:
            self._redis_ops.string_set(system_data_stale(), "0")
            self._collector_stale_armed = False

        event_dict: dict = event.to_dict()  # type: ignore[attr-defined]
        if snapshot:
            event_dict["_snapshot"] = True

        stream = type(event).__name__.lower()
        symbol = event.market  # type: ignore[attr-defined]

        self._raw_writer.write(stream, symbol, event_dict)

        fields = {k: str(v) for k, v in event_dict.items()}
        self._redis_ops.stream_add(hl_stream(symbol, stream), fields, maxlen=10_000)

    def _check_staleness(self) -> None:
        """Set system:data_stale if no events received for >30s."""
        if time.time() - self._last_event_ts > _STALENESS_THRESHOLD_SEC:
            self._redis_ops.string_set(system_data_stale(), "1")
            self._collector_stale_armed = True

    async def _staleness_loop(self) -> None:
        """Periodically check for event staleness."""
        while self._running:
            self._check_staleness()
            await asyncio.sleep(_STALENESS_CHECK_INTERVAL_SEC)
