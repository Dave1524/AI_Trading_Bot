"""Unit tests for HLWebSocketClient and normalize_message — HL-PR-03."""

import asyncio
import json

import pytest
from unittest.mock import patch, AsyncMock

from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.ws_client import HLWebSocketClient
from venues.hyperliquid.normalize import normalize_message
from domain import Trade, L2Book, Candle, OI, Side, Timeframe


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def config() -> HLConfig:
    return HLConfig(
        mainnet_api="https://api.hyperliquid.xyz/info",
        testnet_api="https://api.hyperliquid-testnet.xyz/info",
        mainnet_ws="wss://api.hyperliquid.xyz/ws",
        testnet_ws="wss://api.hyperliquid-testnet.xyz/ws",
        testnet=True,
        symbols=["BTC", "ETH"],
    )


# ---------------------------------------------------------------------------
# HLWebSocketClient — ping
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_send_ping_sends_correct_json(config):
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    mock_ws = AsyncMock()
    client._ws = mock_ws
    await client.send_ping()
    mock_ws.send.assert_called_once_with(json.dumps({"method": "ping"}))


@pytest.mark.asyncio
async def test_send_ping_noop_when_not_connected(config):
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    # _ws is None by default; should not raise
    await client.send_ping()


# ---------------------------------------------------------------------------
# HLWebSocketClient — subscriptions
# ---------------------------------------------------------------------------


def test_subscribe_10_no_error(config):
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    topics = ["trades", "l2Book", "bbo", "candle", "activeAssetCtx"]
    for topic in topics:
        for coin in ["BTC", "ETH"]:
            client.subscribe(topic, coin)
    assert client.get_stats()["subscription_count"] == 10


def test_subscribe_11th_raises(config):
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    for i in range(10):
        client.subscribe("trades", f"COIN{i}")
    with pytest.raises(RuntimeError, match="cap"):
        client.subscribe("trades", "COIN10")


# ---------------------------------------------------------------------------
# HLWebSocketClient — reconnect backoff
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reconnect_exponential_backoff(config):
    """Delays follow 1.0, 2.0, 4.0, 8.0 sequence."""
    sleep_calls = []

    async def counting_sleep(delay):
        sleep_calls.append(delay)
        if len(sleep_calls) >= 4:
            raise asyncio.CancelledError()

    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    client._running = True

    with patch("venues.hyperliquid.ws_client.websockets.connect", side_effect=ConnectionError("down")), \
         patch("venues.hyperliquid.ws_client.asyncio.sleep", counting_sleep):
        try:
            await client._reconnect_loop()
        except asyncio.CancelledError:
            pass

    assert sleep_calls[:4] == [1.0, 2.0, 4.0, 8.0]


@pytest.mark.asyncio
async def test_disconnect_count_increments(config):
    sleep_calls = []

    async def limited_sleep(delay):
        sleep_calls.append(delay)
        if len(sleep_calls) >= 2:
            raise asyncio.CancelledError()

    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    client._running = True

    with patch("venues.hyperliquid.ws_client.websockets.connect", side_effect=ConnectionError("down")), \
         patch("venues.hyperliquid.ws_client.asyncio.sleep", limited_sleep):
        try:
            await client._reconnect_loop()
        except asyncio.CancelledError:
            pass

    assert client.get_stats()["disconnect_count"] >= 2


# ---------------------------------------------------------------------------
# HLWebSocketClient — dispatch + snapshot flag
# ---------------------------------------------------------------------------


def test_snapshot_flag_forwarded_to_callback(config):
    received = []

    def on_msg(event, snapshot=False):
        received.append((event, snapshot))

    client = HLWebSocketClient(config, on_msg)
    raw = {
        "channel": "l2Book",
        "data": {
            "coin": "BTC",
            "time": 1700000000000,
            "levels": [
                [{"px": "50000", "sz": "1.5", "n": 1}],
                [{"px": "50001", "sz": "1.2", "n": 1}],
            ],
            "isSnapshot": True,
        },
    }
    client._dispatch_message(raw)

    assert len(received) == 1
    event, snapshot = received[0]
    assert snapshot is True
    assert isinstance(event, L2Book)


def test_non_snapshot_flag_is_false(config):
    received = []
    client = HLWebSocketClient(config, lambda e, snapshot=False: received.append(snapshot))
    raw = {
        "channel": "l2Book",
        "data": {"coin": "BTC", "time": 1700000000000, "levels": [[], []]},
    }
    client._dispatch_message(raw)
    assert received == [False]


def test_unknown_channel_not_dispatched(config):
    received = []
    client = HLWebSocketClient(config, lambda e, snapshot=False: received.append(e))
    client._dispatch_message({"channel": "unknown_xyz", "data": {}})
    assert received == []


# ---------------------------------------------------------------------------
# normalize_message — null cases
# ---------------------------------------------------------------------------


def test_normalize_unknown_returns_none():
    assert normalize_message({"channel": "unknown_xyz", "data": {}}) is None


def test_normalize_pong_returns_none():
    assert normalize_message({"channel": "pong"}) is None


def test_normalize_bbo_returns_none():
    assert normalize_message({"channel": "bbo", "data": {"coin": "BTC", "time": 1, "bbo": []}}) is None


# ---------------------------------------------------------------------------
# normalize_message — trades
# ---------------------------------------------------------------------------


def test_normalize_trade_returns_trade():
    raw = {
        "channel": "trades",
        "data": [{"coin": "BTC", "side": "B", "px": "50000.0", "sz": "0.01", "time": 1700000000000, "tid": 12345}],
    }
    events = normalize_message(raw)
    assert isinstance(events, list)
    event = events[0]
    assert isinstance(event, Trade)
    assert event.market == "BTC"
    assert event.price == 50000.0
    assert event.qty == 0.01
    assert event.side == Side.LONG
    assert event.trade_id == "12345"
    assert event.exchange_ts == 1700000000000


def test_normalize_trade_sell_side():
    raw = {
        "channel": "trades",
        "data": [{"coin": "ETH", "side": "A", "px": "2500.0", "sz": "0.1", "time": 1700000001000, "tid": 99}],
    }
    events = normalize_message(raw)
    assert isinstance(events, list)
    assert events[0].side == Side.SHORT


def test_normalize_trade_empty_list_returns_none():
    assert normalize_message({"channel": "trades", "data": []}) is None


# ---------------------------------------------------------------------------
# normalize_message — l2Book
# ---------------------------------------------------------------------------


def test_normalize_l2book_returns_l2book():
    raw = {
        "channel": "l2Book",
        "data": {
            "coin": "BTC",
            "time": 1700000000000,
            "levels": [
                [{"px": "50000", "sz": "1.5", "n": 2}],
                [{"px": "50001", "sz": "1.2", "n": 1}],
            ],
        },
    }
    event = normalize_message(raw)
    assert isinstance(event, L2Book)
    assert event.market == "BTC"
    assert event.bids == [[50000.0, 1.5]]
    assert event.asks == [[50001.0, 1.2]]


# ---------------------------------------------------------------------------
# normalize_message — candle
# ---------------------------------------------------------------------------


def test_normalize_candle_returns_candle():
    raw = {
        "channel": "candle",
        "data": {
            "t": 1700000000000,
            "s": "BTC",
            "i": "1m",
            "o": "50000",
            "h": "50100",
            "l": "49900",
            "c": "50050",
            "v": "100.5",
            "n": 500,
        },
    }
    event = normalize_message(raw)
    assert isinstance(event, Candle)
    assert event.market == "BTC"
    assert event.timeframe == Timeframe.M1
    assert event.open == 50000.0
    assert event.trades == 500


# ---------------------------------------------------------------------------
# normalize_message — activeAssetCtx → OI
# ---------------------------------------------------------------------------


def test_normalize_active_asset_ctx_returns_oi():
    raw = {
        "channel": "activeAssetCtx",
        "data": {"coin": "BTC", "ctx": {"openInterest": "12345.67", "funding": "0.0001"}},
    }
    event = normalize_message(raw)
    assert isinstance(event, OI)
    assert event.market == "BTC"
    assert event.open_interest == pytest.approx(12345.67)


# ---------------------------------------------------------------------------
# Regression: Bug 1 — subscribe() must accept and forward interval for candles
# ---------------------------------------------------------------------------


def test_fix_subscribe_candle_includes_interval(config):
    """Candle subscription must include 'interval' field so HL WS doesn't silently drop it."""
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    client.subscribe("candle", "BTC", interval="1m")
    sub = client._subscriptions[0]
    assert sub == {"type": "candle", "coin": "BTC", "interval": "1m"}


def test_fix_subscribe_non_candle_no_interval(config):
    """Non-candle subscriptions must NOT include 'interval' field."""
    client = HLWebSocketClient(config, lambda e, snapshot=False: None)
    client.subscribe("trades", "BTC")
    sub = client._subscriptions[0]
    assert "interval" not in sub
