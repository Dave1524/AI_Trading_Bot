"""HLDataPipelineAgent — WS ingestion, Redis streams, features, staleness, bar-close pub/sub."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any

from agents.base import BaseAgent
from config.schema import GlobalConfig
from domain import Candle
from domain.clock import SystemClock
from domain.types import Timeframe
from features.online import OnlineFeatureEngine
from redis_layer.client import RedisClient
from redis_layer.keys import hl_bar_close, system_data_stale
from storage.raw_writer import RawWriter
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.meta import HLMeta
from venues.hyperliquid.stream_writer import StreamWriter
from venues.hyperliquid.ws_client import HLWebSocketClient

logger = logging.getLogger("polyscalper.agents.hl_data_pipeline")

_STALENESS_THRESHOLD_SEC = 30.0


class HLDataPipelineAgent(BaseAgent):
    """Owns HL WS feed, StreamWriter, OnlineFeatureEngine, RawWriter, SystemClock."""

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        meta: HLMeta,
        redis_client: RedisClient,
        raw_data_dir: str = "data/raw",
    ) -> None:
        super().__init__("hl_data_pipeline", config, redis_client)
        self._hl_config = hl_config
        self._meta = meta
        self._raw_data_dir = raw_data_dir
        self._stream_writer: StreamWriter | None = None
        self._feature_engine: OnlineFeatureEngine | None = None
        self._raw_writer: RawWriter | None = None
        self._clock: SystemClock | None = None
        self._ws: HLWebSocketClient | None = None
        self._ws_thread: threading.Thread | None = None
        self._ws_stop = threading.Event()
        self._last_event_ts: float = 0.0

    def _get_cycle_interval_sec(self) -> float:
        return 5.0

    def _initialize(self) -> None:
        self._stream_writer = StreamWriter(self.redis_ops)
        self._feature_engine = OnlineFeatureEngine(self.redis_ops)
        self._raw_writer = RawWriter(self._raw_data_dir, self.redis_ops)
        self._clock = SystemClock(self.redis_ops)
        self._last_event_ts = 0.0
        self._ws_stop.clear()
        self._ws = HLWebSocketClient(self._hl_config, self._on_ws_event)
        for symbol in self._hl_config.symbols:
            self._ws.subscribe("l2Book", symbol)
            self._ws.subscribe("trades", symbol)
            self._ws.subscribe("candle", symbol, interval="1m")
            self._ws.subscribe("activeAssetCtx", symbol)
        self._ws_thread = threading.Thread(
            target=self._ws_thread_main, daemon=True, name="hl-pipeline-ws"
        )
        self._ws_thread.start()

    def _ws_thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._ws_async_main())
        finally:
            try:
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    loop.run_until_complete(
                        asyncio.gather(*pending, return_exceptions=True)
                    )
            except Exception:
                logger.debug("HL pipeline WS loop cleanup", exc_info=True)
            loop.close()

    async def _ws_async_main(self) -> None:
        assert self._ws is not None
        await self._ws.connect()
        while not self._ws_stop.is_set():
            await asyncio.sleep(0.25)
        await self._ws.disconnect()

    def _on_ws_event(self, raw_event: Any, snapshot: bool = False) -> None:
        assert self._stream_writer is not None
        assert self._feature_engine is not None
        assert self._raw_writer is not None
        assert self._clock is not None
        self._last_event_ts = time.time()
        try:
            if not snapshot:
                self._stream_writer.write(raw_event)
            self._feature_engine.on_event(raw_event)
            _ts = getattr(raw_event, "exchange_ts", None)
            if _ts is not None:
                self._clock.update_from_exchange(_ts)
                self._clock.skew_ok()
            d = raw_event.model_dump(mode="json")
            if snapshot:
                d["_snapshot"] = True
            stream = type(raw_event).__name__.lower()
            self._raw_writer.write(stream, raw_event.market, d)
            if isinstance(raw_event, Candle) and raw_event.timeframe == Timeframe.M1:
                self.redis_ops.publish(hl_bar_close(raw_event.market), "")
        except Exception:
            logger.error("_on_ws_event: unexpected error", exc_info=True)

    def run_cycle(self) -> None:
        self._check_staleness()
        if self._raw_writer is not None:
            self._raw_writer.rotate_if_needed()

    def _check_staleness(self) -> None:
        if self._last_event_ts == 0.0:
            return
        if time.time() - self._last_event_ts > _STALENESS_THRESHOLD_SEC:
            self.redis_ops.string_set(system_data_stale(), "1")
        else:
            self.redis_ops.string_set(system_data_stale(), "0")

    def _cleanup(self) -> None:
        self._ws_stop.set()
        if self._ws_thread is not None and self._ws_thread.is_alive():
            self._ws_thread.join(timeout=20.0)
        if self._raw_writer is not None:
            try:
                self._raw_writer.flush_manifest()
            except Exception:
                logger.warning("RawWriter flush_manifest failed", exc_info=True)
