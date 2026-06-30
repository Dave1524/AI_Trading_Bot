"""HLDataPipelineAgent — WS ingestion, Redis streams, features, staleness, bar-close pub/sub."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any

from agents.base import BaseAgent
from agents.concerns import (
    HeartbeatPublisher,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from config.schema import GlobalConfig
from domain import Candle
from domain.clock import SystemClock
from domain.types import Timeframe
from features.online import OnlineFeatureEngine
from redis_layer.client import RedisClient
from redis_layer.keys import hl_bar_close, system_data_stale
from storage.raw_writer import RawWriter
from venues.hyperliquid.backfill import CandleBackfiller
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.funding_feed import FundingFeed
from venues.hyperliquid.info_client import HLInfoClient
from venues.hyperliquid.meta import HLMeta
from venues.hyperliquid.stream_writer import StreamWriter
from venues.hyperliquid.ws_client import HLWebSocketClient

logger = logging.getLogger("polyscalper.agents.hl_data_pipeline")

_STALENESS_THRESHOLD_SEC = 30.0

# HTF (re-basing epic) startup warmup. The live 1d strategies (hl_ewmac 64/256,
# hl_v_reversal, hl_range_reversion) accrue only one daily bar/day from the live
# stream, so a cold start would take ~8 months to warm EWMAC's 256-bar slow span.
# Seed enough HTF history on startup that they can evaluate on the next live close.
# Depth ≥ the EWMAC slow span (256) with generous headroom; the closed-candle
# retention cap (_CLOSED_CANDLES_MAXLEN=500) holds it without trimming below need.
# 4h is seeded to warm the substrate even though no 4h strategy is live yet.
# {interval: bars to seed}. A static "≥ slowest HTF warmup" default — no knob.
_HTF_BACKFILL_DEPTHS: dict[str, int] = {"1d": 400, "4h": 400}

# Funding accrues hourly on HL — poll the funding-history feed on a slow cadence
# (well off the critical path; the carry sleeve reads predicted/cumulative funding).
_FUNDING_POLL_INTERVAL_SEC = 300.0

# Exchange-skew halt threshold. The measured offset is (local_arrival - exchange_ts),
# which includes normal WS transport latency (~1s for HL), not just clock skew — so the
# threshold sits well above that. Candle bar-OPEN timestamps are excluded entirely (see
# _track_clock_skew); they are not point-in-time samples and would falsely trip the halt.
_SKEW_THRESHOLD_MS = 2000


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
        self._info_client: HLInfoClient | None = None
        self._backfiller: CandleBackfiller | None = None
        self._funding_feed: FundingFeed | None = None
        self._last_funding_poll_ts: float = 0.0
        self._ws: HLWebSocketClient | None = None
        self._ws_thread: threading.Thread | None = None
        self._ws_stop = threading.Event()
        self._last_event_ts: float = 0.0
        sys_cfg = config.system
        self._heartbeat = HeartbeatPublisher(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            status_callback=lambda: self._status,
            interval_sec=sys_cfg.heartbeat_interval_sec,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._safe_state = SafeStateManager(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._redis_health = RedisHealthGuard(
            agent_name=self.name,
            redis_client=self.redis_client,
            base_delay_sec=sys_cfg.redis_reconnect_base_delay_sec,
            max_delay_sec=sys_cfg.redis_reconnect_max_delay_sec,
        )
        self._sync_loop = SyncCycleLoop(
            agent_name=self.name,
            shutdown_event=self._shutdown_event,
            run_cycle=self.run_cycle,
            interval_sec_callable=self._get_cycle_interval_sec,
            safe_state=self._safe_state,
            redis_health=self._redis_health,
            running_callback=lambda: self._running,
            pause_resume_callbacks=(self._pause, self._resume),
        )

    def _get_cycle_interval_sec(self) -> float:
        return 5.0

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize(self) -> None:
        try:
            self._stream_writer = StreamWriter(self.redis_ops)
            self._feature_engine = OnlineFeatureEngine(self.redis_ops)
            self._raw_writer = RawWriter(self._raw_data_dir, self.redis_ops)
            self._clock = SystemClock(self.redis_ops)
            self._info_client = HLInfoClient(self._hl_config)
            self._backfiller = CandleBackfiller(self._info_client)
            self._funding_feed = FundingFeed(self._info_client, self.redis_ops)
            self._backfill_features()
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
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def _backfill_features(self) -> None:
        """Warm 5m/15m indicators from recent 1m history before live data flows.

        Best-effort: a fetch failure for a symbol logs and degrades to cold warmup
        rather than halting the pipeline. Backfilled candles are replayed ONLY through
        the feature engine — never the stream writer, raw writer, clock-skew gate, or
        bar-close pub/sub — so they cannot emit phantom signals, write to live streams,
        or trip the staleness halt.
        """
        if self._backfiller is None or self._feature_engine is None:
            return
        now_ms = int(time.time() * 1000)
        for symbol in self._hl_config.symbols:
            self._backfill_symbol(symbol, now_ms)
            self._backfill_htf(symbol, now_ms)

    def _backfill_symbol(self, symbol: str, now_ms: int) -> None:
        assert self._backfiller is not None
        assert self._feature_engine is not None
        try:
            candles = self._backfiller.fetch(symbol, now_ms)
        except Exception:
            logger.warning(
                "[hl_data_pipeline] candle backfill failed for %s; cold warmup",
                symbol,
                exc_info=True,
            )
            return
        for candle in candles:
            self._feature_engine.on_event(candle)
        logger.info(
            "[hl_data_pipeline] backfilled %d 1m candles for %s (5m/15m incl. adx_15m warm)",
            len(candles),
            symbol,
        )

    def _backfill_htf(self, symbol: str, now_ms: int) -> None:
        """Seed HTF (4h/1d) closed-candle history + per-interval feature warmup.

        Best-effort per interval: a fetch failure logs and degrades to cold warmup
        rather than halting. Seeded HTF candles are replayed ONLY through the feature
        engine's warmup path (warmup_htf_bar) — never the stream writer, raw writer,
        clock-skew gate, bar-close pub/sub, or staleness flag — so they cannot emit
        phantom signals, write to live streams, or trip the halt. The TA agent seeds
        its per-interval change-detect cursor from the resulting snapshot at init, so
        the first live evaluation is the next live HTF close, not the replayed bars.
        """
        from market_data.candles import ClosedBar

        assert self._backfiller is not None
        assert self._feature_engine is not None
        for interval, depth in _HTF_BACKFILL_DEPTHS.items():
            try:
                candles = self._backfiller.fetch_interval(
                    symbol, interval, depth=depth, now_ms=now_ms
                )
            except Exception:
                logger.warning(
                    "[hl_data_pipeline] HTF backfill failed for %s %s; cold warmup",
                    symbol,
                    interval,
                    exc_info=True,
                )
                continue
            for candle in candles:
                bar = ClosedBar(
                    symbol=symbol,
                    timeframe=interval,
                    open_ts_ms=candle.exchange_ts,
                    open=candle.open,
                    high=candle.high,
                    low=candle.low,
                    close=candle.close,
                    volume=candle.volume,
                    trades=candle.trades,
                    bar_count=1,
                )
                self._feature_engine.warmup_htf_bar(symbol, bar)
            logger.info(
                "[hl_data_pipeline] HTF-backfilled %d %s candles for %s",
                len(candles),
                interval,
                symbol,
            )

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
            self._track_clock_skew(raw_event)
            d = raw_event.model_dump(mode="json")
            if snapshot:
                d["_snapshot"] = True
            stream = type(raw_event).__name__.lower()
            self._raw_writer.write(stream, raw_event.market, d)
            if isinstance(raw_event, Candle) and raw_event.timeframe == Timeframe.M1:
                self.redis_ops.publish(hl_bar_close(raw_event.market), "")
        except Exception:
            logger.error("_on_ws_event: unexpected error", exc_info=True)

    def _track_clock_skew(self, raw_event: Any) -> None:
        """Drive exchange-skew detection from point-in-time events only.

        A Candle's ``exchange_ts`` is the bar-OPEN time — up to one timeframe behind
        wall-clock — so feeding it into the skew EMA falsely trips the staleness halt.
        """
        if isinstance(raw_event, Candle):
            return
        exchange_ts = getattr(raw_event, "exchange_ts", None)
        if exchange_ts is None:
            return
        self._clock.update_from_exchange(exchange_ts)
        self._clock.skew_ok(_SKEW_THRESHOLD_MS)

    def run_cycle(self) -> None:
        self._check_staleness()
        if self._raw_writer is not None:
            self._raw_writer.rotate_if_needed()
        self._poll_funding()

    def _poll_funding(self) -> None:
        """Slow-cadence funding-history poll (B2 carry feed).

        Off the critical path: funding accrues hourly so a 5-minute poll is
        ample. Each refresh persists predicted + cumulative funding to Redis and
        surfaces it into every symbol's feature snapshot. Failure-safe — a feed
        error leaves funding keys absent and never halts the pipeline.
        """
        if self._funding_feed is None or self._feature_engine is None:
            return
        now = time.time()
        if now - self._last_funding_poll_ts < _FUNDING_POLL_INTERVAL_SEC:
            return
        self._last_funding_poll_ts = now
        for symbol in self._hl_config.symbols:
            snap = self._funding_feed.refresh(symbol)
            if snap is None:
                continue
            self._feature_engine.set_funding(
                symbol,
                predicted_funding_rate=snap.predicted_funding_rate,
                cumulative_funding=snap.cumulative_funding,
                funding_interval_count=snap.funding_interval_count,
            )

    def _check_staleness(self) -> None:
        if self._last_event_ts == 0.0:
            return
        if time.time() - self._last_event_ts > _STALENESS_THRESHOLD_SEC:
            self.redis_ops.string_set(system_data_stale(), "1")
        else:
            self.redis_ops.string_set(system_data_stale(), "0")

    def _cleanup(self) -> None:
        self._heartbeat.stop()
        self._ws_stop.set()
        if self._ws_thread is not None and self._ws_thread.is_alive():
            self._ws_thread.join(timeout=20.0)
        if self._raw_writer is not None:
            try:
                self._raw_writer.flush_manifest()
            except Exception:
                logger.warning("RawWriter flush_manifest failed", exc_info=True)
