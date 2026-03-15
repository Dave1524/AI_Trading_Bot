"""HLWebSocketClient — multiplexed WebSocket client for Hyperliquid."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Callable

import websockets

from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.normalize import normalize_message

logger = logging.getLogger("polyscalper.hl.ws")

MAX_SUBSCRIPTIONS = 10
PING_INTERVAL_SEC = 15.0
PONG_TIMEOUT_SEC = 5.0
RECONNECT_DELAY_MIN = 1.0
RECONNECT_DELAY_MAX = 30.0


def _extract_snapshot_flag(raw: dict) -> bool:
    """Returns raw["data"]["isSnapshot"] if data is dict, else False."""
    data = raw.get("data")
    if isinstance(data, dict):
        return bool(data.get("isSnapshot", False))
    return False


class HLWebSocketClient:
    def __init__(self, config: HLConfig, on_message_cb: Callable) -> None:
        """
        config        — HLConfig; ws_url used for connection
        on_message_cb — called as on_message_cb(event, snapshot=True|False)
                        where event is a domain event, snapshot=True on isSnapshot messages
        """
        self._config: HLConfig = config
        self._on_message_cb: Callable = on_message_cb
        self._subscriptions: list[dict] = []
        self._disconnect_count: int = 0
        self._ws: Any = None
        self._running: bool = False
        self._loop_task: asyncio.Task | None = None

    async def connect(self) -> None:
        """Start the reconnect loop as a background asyncio task."""
        self._running = True
        self._loop_task = asyncio.create_task(self._reconnect_loop())

    async def disconnect(self) -> None:
        """Stop the loop, close WS, cancel task."""
        self._running = False
        if self._ws is not None:
            await self._ws.close()
        if self._loop_task is not None:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass

    def subscribe(self, topic: str, coin: str, interval: str | None = None) -> None:
        """
        Register a subscription. Raises RuntimeError if cap exceeded.
        Subscriptions are re-sent to WS on each (re)connect.
        interval — required for "candle" subs (e.g. "1m"); omit for all others.
        """
        if len(self._subscriptions) >= MAX_SUBSCRIPTIONS:
            raise RuntimeError(f"Subscription cap ({MAX_SUBSCRIPTIONS}) exceeded")
        sub = {"type": topic, "coin": coin}
        if interval is not None:
            sub["interval"] = interval
        self._subscriptions.append(sub)

    async def send_ping(self) -> None:
        """Send {"method": "ping"} on the active WS. No-op if not connected."""
        if self._ws is None:
            return
        await self._ws.send(json.dumps({"method": "ping"}))

    async def _reconnect_loop(self) -> None:
        """
        Main loop: connect → message_loop → on failure increment disconnect_count,
        sleep(delay), double delay (capped at RECONNECT_DELAY_MAX), retry.
        Resets delay to RECONNECT_DELAY_MIN on successful connect.
        """
        delay = RECONNECT_DELAY_MIN
        while self._running:
            try:
                logger.info("WS connecting to %s", self._config.ws_url)
                async with websockets.connect(self._config.ws_url) as ws:
                    self._ws = ws
                    delay = RECONNECT_DELAY_MIN  # reset on successful connect
                    logger.info("WS connected to %s", self._config.ws_url)
                    for sub in self._subscriptions:
                        await ws.send(
                            json.dumps({"method": "subscribe", "subscription": sub})
                        )
                        logger.info("WS subscribed: %s", sub)
                    try:
                        await self._message_loop(ws)
                    finally:
                        self._ws = None
                        logger.warning("WS message loop exited")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.error("WS connection error (disconnect #%d)", self._disconnect_count + 1, exc_info=True)
                self._ws = None
                self._disconnect_count += 1

            if self._running:
                logger.info("WS reconnecting in %.1fs", delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, RECONNECT_DELAY_MAX)

    async def _message_loop(self, ws) -> None:
        """
        Read messages with asyncio.wait_for(ws.recv(), timeout=1.0).
        Handles pong tracking, ping keepalive, and pong timeout detection.
        """
        last_ping_ts = time.monotonic()
        last_pong_ts = time.monotonic()  # fresh connect is not immediately stale

        while self._running:
            try:
                raw_str = await asyncio.wait_for(ws.recv(), timeout=1.0)
                raw = json.loads(raw_str)

                if raw.get("channel") == "pong":
                    last_pong_ts = time.monotonic()
                    continue

                now = time.monotonic()
                if now - last_ping_ts >= PING_INTERVAL_SEC:
                    await self.send_ping()
                    last_ping_ts = now

                if now - last_pong_ts > PING_INTERVAL_SEC + PONG_TIMEOUT_SEC:
                    raise ConnectionError("Pong timeout")

                self._dispatch_message(raw)

            except asyncio.TimeoutError:
                now = time.monotonic()
                if now - last_ping_ts >= PING_INTERVAL_SEC:
                    await self.send_ping()
                    last_ping_ts = now
                if now - last_pong_ts > PING_INTERVAL_SEC + PONG_TIMEOUT_SEC:
                    raise ConnectionError("Pong timeout")
                continue

    def _dispatch_message(self, raw: dict) -> None:
        """
        Extract isSnapshot flag, normalize raw to domain event(s),
        call on_message_cb(event, snapshot=is_snapshot) once per event.
        Trades channel returns a list; all other channels return a single event.
        """
        is_snapshot = _extract_snapshot_flag(raw)
        result = normalize_message(raw)
        if result is None:
            return
        if isinstance(result, list):
            for event in result:
                self._on_message_cb(event, snapshot=is_snapshot)
        else:
            self._on_message_cb(result, snapshot=is_snapshot)

    def get_stats(self) -> dict:
        """Returns {"disconnect_count": int, "subscription_count": int}"""
        return {
            "disconnect_count": self._disconnect_count,
            "subscription_count": len(self._subscriptions),
        }
