"""Polymarket CLOB WebSocket client for live order book data.

Uses wss://ws-subscriptions-clob.polymarket.com/ws/market.
Handles best_bid_ask and book events; PING every 10s; dynamic subscribe/unsubscribe.
"""

import asyncio
import json
import logging
import threading
import time
from dataclasses import dataclass

import websockets

from .clob_client import ClobOdds

logger = logging.getLogger("polyscalper.data_pipeline.clob_ws")

DEFAULT_WS_URL = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
PING_INTERVAL_SEC = 10
SUBSCRIPTION_CHECK_INTERVAL_SEC = 1.0


@dataclass
class _OddsState:
    best_bid: float
    best_ask: float
    mid: float
    timestamp: float


class ClobWsClient:
    """Polymarket CLOB WebSocket client for live best bid/ask.

    Runs in a background thread. Call start() to begin, stop() to shutdown.
    Use subscribe() / unsubscribe() to manage token_ids. Pipeline reads via get_odds().
    """

    def __init__(
        self,
        url: str = DEFAULT_WS_URL,
        reconnect_base_delay: float = 1.0,
        reconnect_max_delay: float = 30.0,
    ) -> None:
        self.url = url
        self.reconnect_base_delay = reconnect_base_delay
        self.reconnect_max_delay = reconnect_max_delay
        self._odds: dict[str, _OddsState] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pending_subscribe: list[str] | None = None
        self._pending_unsubscribe: list[str] | None = None
        self._pending_lock = threading.Lock()
        self._subscribed: set[str] = set()

    def get_odds(self, token_id: str) -> ClobOdds | None:
        """Return latest CLOB odds for token_id, or None if no data yet."""
        with self._lock:
            state = self._odds.get(token_id)
            if state is None:
                return None
            return ClobOdds(
                best_bid=state.best_bid,
                best_ask=state.best_ask,
                mid=state.mid,
                timestamp=state.timestamp,
            )

    def subscribe(self, token_ids: list[str]) -> None:
        """Request subscription to these token_ids. Applied by WS loop."""
        if not token_ids:
            return
        with self._pending_lock:
            self._pending_subscribe = token_ids

    def unsubscribe(self, token_ids: list[str]) -> None:
        """Request unsubscription from these token_ids. Applied by WS loop."""
        if not token_ids:
            return
        with self._pending_lock:
            self._pending_unsubscribe = token_ids

    def start(self) -> None:
        """Start the WebSocket listener in a background thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="clob-ws",
        )
        self._thread.start()
        logger.info("[CLOB-WS] Started: %s", self.url)

    def stop(self) -> None:
        """Stop the WebSocket listener."""
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)
        self._thread = None
        logger.info("[CLOB-WS] Stopped")

    def _run_loop(self) -> None:
        asyncio.run(self._async_loop())

    async def _async_loop(self) -> None:
        delay = self.reconnect_base_delay
        while not self._stop.is_set():
            try:
                async with websockets.connect(
                    self.url,
                    close_timeout=5,
                ) as ws:
                    delay = self.reconnect_base_delay
                    logger.info("[CLOB-WS] Connected")
                    await self._send_initial_subscription(ws)
                    await asyncio.gather(
                        self._reader(ws),
                        self._subscription_checker(ws),
                        self._ping_sender(ws),
                    )
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning("[CLOB-WS] Disconnect: %s. Reconnecting in %.1fs", e, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, self.reconnect_max_delay)

    async def _send_initial_subscription(self, ws) -> None:
        """Send initial subscription. Use empty list if nothing subscribed yet."""
        with self._pending_lock:
            ids = list(self._subscribed) if self._subscribed else []
        msg = {
            "assets_ids": ids,
            "type": "market",
            "custom_feature_enabled": True,
        }
        await ws.send(json.dumps(msg))
        logger.debug("[CLOB-WS] Initial subscribe: %d assets", len(ids))

    async def _reader(self, ws) -> None:
        async for raw in ws:
            if self._stop.is_set():
                break
            self._handle_message(raw)

    async def _subscription_checker(self, ws) -> None:
        while not self._stop.is_set():
            await asyncio.sleep(SUBSCRIPTION_CHECK_INTERVAL_SEC)
            to_sub: list[str] | None = None
            to_unsub: list[str] | None = None
            with self._pending_lock:
                if self._pending_subscribe is not None:
                    to_sub = self._pending_subscribe
                    self._pending_subscribe = None
                if self._pending_unsubscribe is not None:
                    to_unsub = self._pending_unsubscribe
                    self._pending_unsubscribe = None
            try:
                if to_sub:
                    await ws.send(
                        json.dumps({
                            "assets_ids": to_sub,
                            "operation": "subscribe",
                            "custom_feature_enabled": True,
                        })
                    )
                    with self._pending_lock:
                        self._subscribed.update(to_sub)
                    logger.debug("[CLOB-WS] Subscribed: %d assets", len(to_sub))
                if to_unsub:
                    await ws.send(
                        json.dumps({
                            "assets_ids": to_unsub,
                            "operation": "unsubscribe",
                        })
                    )
                    with self._pending_lock:
                        self._subscribed -= set(to_unsub)
                    with self._lock:
                        for tid in to_unsub:
                            self._odds.pop(tid, None)
                    logger.debug("[CLOB-WS] Unsubscribed: %d assets", len(to_unsub))
            except Exception as e:
                logger.debug("[CLOB-WS] Subscription send failed: %s", e)

    async def _ping_sender(self, ws) -> None:
        while not self._stop.is_set():
            await asyncio.sleep(PING_INTERVAL_SEC)
            try:
                await ws.send("PING")
            except Exception:
                break

    def _handle_message(self, raw: str | bytes) -> None:
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            if raw.strip() == "PONG":
                return
            data = json.loads(raw)
            # Polymarket WS sometimes sends a list of events in a single frame
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict):
                        self._dispatch(item)
                return
            if isinstance(data, dict):
                self._dispatch(data)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError, AttributeError) as e:
            logger.debug("[CLOB-WS] Parse error: %s", e)

    def _dispatch(self, data: dict) -> None:
        event_type = data.get("event_type")
        if event_type == "best_bid_ask":
            self._handle_best_bid_ask(data)
        elif event_type == "book":
            self._handle_book(data)
        elif event_type == "price_change":
            self._handle_price_change(data)

    def _handle_best_bid_ask(self, data: dict) -> None:
        asset_id = data.get("asset_id")
        if not asset_id:
            return
        best_bid = _parse_price(data.get("best_bid"))
        best_ask = _parse_price(data.get("best_ask"))
        if best_bid is None or best_ask is None:
            return
        ts_raw = data.get("timestamp", "")
        ts = _parse_timestamp(ts_raw)
        mid = (best_bid + best_ask) / 2.0 if (best_bid + best_ask) > 0 else 0.5
        with self._lock:
            self._odds[asset_id] = _OddsState(
                best_bid=best_bid,
                best_ask=best_ask,
                mid=mid,
                timestamp=ts,
            )

    def _handle_book(self, data: dict) -> None:
        asset_id = data.get("asset_id")
        if not asset_id:
            return
        bids = data.get("bids") or []
        asks = data.get("asks") or []
        if not bids or not asks:
            return
        best_bid = _price_from_level(bids[0])
        best_ask = _price_from_level(asks[0])
        if best_bid is None or best_ask is None:
            return
        ts_raw = data.get("timestamp", "")
        ts = _parse_timestamp(ts_raw)
        mid = (best_bid + best_ask) / 2.0 if (best_bid + best_ask) > 0 else 0.5
        with self._lock:
            self._odds[asset_id] = _OddsState(
                best_bid=best_bid,
                best_ask=best_ask,
                mid=mid,
                timestamp=ts,
            )

    def _handle_price_change(self, data: dict) -> None:
        """price_change includes best_bid/best_ask per asset in price_changes."""
        for pc in data.get("price_changes") or []:
            asset_id = pc.get("asset_id")
            if not asset_id:
                continue
            best_bid = _parse_price(pc.get("best_bid"))
            best_ask = _parse_price(pc.get("best_ask"))
            if best_bid is not None and best_ask is not None:
                ts = _parse_timestamp(data.get("timestamp", ""))
                mid = (best_bid + best_ask) / 2.0 if (best_bid + best_ask) > 0 else 0.5
                with self._lock:
                    self._odds[asset_id] = _OddsState(
                        best_bid=best_bid,
                        best_ask=best_ask,
                        mid=mid,
                        timestamp=ts,
                    )


def _parse_price(v) -> float | None:
    if v is None:
        return None
    try:
        return float(v)
    except (ValueError, TypeError):
        return None


def _parse_timestamp(v) -> float:
    if not v:
        return time.time()
    try:
        x = float(v)
        if x > 1e12:
            return x / 1000.0
        return x
    except (ValueError, TypeError):
        return time.time()


def _price_from_level(entry) -> float | None:
    if isinstance(entry, dict) and "price" in entry:
        return _parse_price(entry["price"])
    if isinstance(entry, (list, tuple)) and len(entry) >= 1:
        return _parse_price(entry[0])
    return None
