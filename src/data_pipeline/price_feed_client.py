"""Price feed client — Binance WebSocket with reconnect and staleness tracking."""

import asyncio
import json
import logging
import threading
import time
from dataclasses import dataclass, field

import websockets

logger = logging.getLogger("polyscalper.data_pipeline.price_feed")

BINANCE_WS_URL = "wss://stream.binance.com:9443/ws/btcusdt@kline_1m"

DEFAULT_PRICE_FEEDS: dict[str, str] = {
    "btc": "wss://stream.binance.com:9443/ws/btcusdt@kline_1m",
    "eth": "wss://stream.binance.com:9443/ws/ethusdt@kline_1m",
    "sol": "wss://stream.binance.com:9443/ws/solusdt@kline_1m",
}


@dataclass
class PricePoint:
    """Single price observation for Redis sorted set."""

    timestamp: float
    price: float


class PriceFeedClient:
    """Binance WebSocket price feed with reconnect and last-price tracking.

    Runs in a background thread. Call start() to begin, stop() to shutdown.
    last_price and last_price_timestamp are updated on each kline close.
    """

    def __init__(
        self,
        url: str = BINANCE_WS_URL,
        reconnect_base_delay: float = 1.0,
        reconnect_max_delay: float = 30.0,
    ) -> None:
        self.url = url
        self.reconnect_base_delay = reconnect_base_delay
        self.reconnect_max_delay = reconnect_max_delay
        self._last_price: float | None = None
        self._last_price_timestamp: float | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._healthy_heartbeats = 0

    @property
    def last_price(self) -> float | None:
        with self._lock:
            return self._last_price

    @property
    def last_price_timestamp(self) -> float | None:
        with self._lock:
            return self._last_price_timestamp

    def _set_price(self, ts: float, price: float) -> None:
        with self._lock:
            self._last_price = price
            self._last_price_timestamp = ts
            self._healthy_heartbeats += 1

    def get_latest(self) -> PricePoint | None:
        """Return latest price point or None if no data yet."""
        with self._lock:
            if self._last_price is not None and self._last_price_timestamp is not None:
                return PricePoint(timestamp=self._last_price_timestamp, price=self._last_price)
        return None

    def start(self) -> None:
        """Start the WebSocket listener in a background thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="price-feed-ws",
        )
        self._thread.start()
        logger.info("[PriceFeed] WebSocket started: %s", self.url)

    def stop(self) -> None:
        """Stop the WebSocket listener."""
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)
        self._thread = None
        logger.info("[PriceFeed] WebSocket stopped")

    def _run_loop(self) -> None:
        """Sync wrapper that runs async WebSocket loop."""
        asyncio.run(self._async_loop())

    async def _async_loop(self) -> None:
        """Async WebSocket loop with reconnect."""
        delay = self.reconnect_base_delay
        while not self._stop.is_set():
            try:
                async with websockets.connect(
                    self.url,
                    ping_interval=20,
                    ping_timeout=60,
                    close_timeout=5,
                ) as ws:
                    delay = self.reconnect_base_delay
                    logger.info("[PriceFeed] Connected")
                    async for msg in ws:
                        if self._stop.is_set():
                            break
                        self._handle_message(msg)
            except Exception as e:
                logger.warning("[PriceFeed] Disconnect: %s. Reconnecting in %.1fs", e, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, self.reconnect_max_delay)

    def _handle_message(self, raw: str | bytes) -> None:
        """Parse Binance kline message and update last price on close."""
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            data = json.loads(raw)
            if data.get("e") != "kline":
                return
            k = data.get("k")
            if not k or not k.get("x"):
                return
            close_time_ms = int(k.get("T", 0))
            close_price = float(k.get("c", 0))
            ts = close_time_ms / 1000.0
            self._set_price(ts, close_price)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.debug("[PriceFeed] Parse error: %s", e)


class MultiAssetPriceFeedClient:
    """Composes one PriceFeedClient per asset from config price_feeds mapping.

    Provides start/stop for all feeds and get_latest(asset) per-asset lookup.
    """

    def __init__(self, price_feeds: dict[str, str] | None = None) -> None:
        feeds = price_feeds or DEFAULT_PRICE_FEEDS
        self._clients: dict[str, PriceFeedClient] = {
            asset: PriceFeedClient(url=url) for asset, url in feeds.items()
        }

    @property
    def assets(self) -> list[str]:
        return list(self._clients.keys())

    def start(self) -> None:
        for asset, client in self._clients.items():
            logger.info("[MultiAssetPriceFeed] Starting feed for %s", asset)
            client.start()

    def stop(self) -> None:
        for asset, client in self._clients.items():
            logger.info("[MultiAssetPriceFeed] Stopping feed for %s", asset)
            client.stop()

    def get_latest(self, asset: str) -> PricePoint | None:
        """Return latest price point for given asset, or None."""
        client = self._clients.get(asset)
        if client is None:
            return None
        return client.get_latest()

    def get_client(self, asset: str) -> PriceFeedClient | None:
        """Return the underlying PriceFeedClient for an asset."""
        return self._clients.get(asset)
