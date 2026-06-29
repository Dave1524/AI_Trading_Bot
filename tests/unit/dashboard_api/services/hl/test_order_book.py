"""Tests for dashboard_api.services.hl.order_book — candles, book, trades."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest

from dashboard_api.services.hl.order_book import (
    load_candles,
    load_order_book,
    load_recent_trades,
    stream_entries,
)


class _FakeRemote:
    def __init__(
        self,
        *,
        order_book: dict[str, Any] | None = None,
        mid: float | None = None,
        candles: list[dict[str, Any]] | None = None,
    ) -> None:
        self._order_book = order_book
        self._mid = mid
        self._candles = candles

    def fetch_order_book(self, symbol: str) -> dict[str, Any] | None:
        return self._order_book

    def fetch_mid(self, symbol: str) -> float | None:
        return self._mid

    def fetch_candles(self, symbol: str, timeframe: str, limit: int) -> list[dict[str, Any]]:
        return list(self._candles) if self._candles is not None else []


class TestStreamEntries:
    def test_returns_empty_on_none_ops(self) -> None:
        assert stream_entries(None, "some:key", 5) == []

    def test_returns_entries_from_stream(self, redis_ops) -> None:
        redis_ops.stream_add("test:stream", {"val": "a"})
        redis_ops.stream_add("test:stream", {"val": "b"})
        entries = stream_entries(redis_ops, "test:stream", 10)
        assert len(entries) == 2

    def test_returns_empty_on_missing_key(self, redis_ops) -> None:
        result = stream_entries(redis_ops, "hl:stream:GHOST:l2book", 5)
        assert result == []


class TestLoadCandles:
    def test_returns_closed_candles_from_sorted_set(self, redis_ops) -> None:
        candle = {"time": 1_000, "open": 100.0, "high": 110.0, "low": 95.0, "close": 105.0, "volume": 10.0}
        redis_ops.sorted_set_add("hl:closed_candles:BTC:1m", {json.dumps(candle): 1_000.0})
        result = load_candles("BTC", "1m", 100, redis_ops, _FakeRemote())
        assert len(result) == 1
        assert result[0]["close"] == 105.0

    def test_merges_rest_history_when_local_shallow(self, redis_ops) -> None:
        local = {"time": 5_000, "open": 200.0, "high": 210.0, "low": 195.0, "close": 205.0, "volume": 5.0}
        redis_ops.sorted_set_add("hl:closed_candles:BTC:1h", {json.dumps(local): 5_000.0})
        rest = [{"time": 1_000, "open": 100.0, "high": 105.0, "low": 95.0, "close": 102.0, "volume": 20.0}]
        result = load_candles("BTC", "1h", 2000, redis_ops, _FakeRemote(candles=rest))
        assert len(result) == 2
        # Ascending order
        assert result[0]["time"] < result[1]["time"]

    def test_local_wins_timestamp_conflict(self, redis_ops) -> None:
        local = {"time": 1_000, "open": 100.0, "high": 110.0, "low": 95.0, "close": 999.0, "volume": 5.0}
        redis_ops.sorted_set_add("hl:closed_candles:BTC:1m", {json.dumps(local): 1_000.0})
        rest = [{"time": 1_000, "open": 100.0, "high": 105.0, "low": 95.0, "close": 111.0, "volume": 1.0}]
        result = load_candles("BTC", "1m", 100, redis_ops, _FakeRemote(candles=rest))
        assert len(result) == 1
        assert result[0]["close"] == 999.0  # local wins

    def test_returns_empty_on_none_ops(self) -> None:
        result = load_candles("BTC", "1m", 100, None, _FakeRemote())
        assert result == []


class TestLoadOrderBook:
    def test_prefers_rest_book(self, redis_ops) -> None:
        rest = {"bids": [{"price": 100.0, "size": 1.0, "total": 1.0}], "asks": [], "spread": None, "spreadBps": None, "lastUpdated": None}
        result = load_order_book(redis_ops, "BTC", _FakeRemote(order_book=rest))
        assert result == rest

    def test_falls_back_to_redis_stream_when_rest_none(self, redis_ops) -> None:
        ts = int(time.time() * 1000)
        redis_ops.stream_add(
            "hl:stream:BTC:l2book",
            {
                "exchange_ts": str(ts),
                "bids": json.dumps([[65000.0, 1.0]]),
                "asks": json.dumps([[65001.0, 1.0]]),
            },
        )
        result = load_order_book(redis_ops, "BTC", _FakeRemote(order_book=None))
        assert len(result["bids"]) == 1
        assert result["bids"][0]["price"] == 65000.0

    def test_empty_book_on_no_data(self, redis_ops) -> None:
        result = load_order_book(redis_ops, "BTC", _FakeRemote(order_book=None))
        assert result["bids"] == []
        assert result["asks"] == []


class TestLoadRecentTrades:
    def test_returns_empty_on_none_ops(self) -> None:
        assert load_recent_trades(None, "BTC") == []

    def test_parses_trade_stream(self, redis_ops) -> None:
        ts = int(time.time() * 1000)
        redis_ops.stream_add(
            "hl:stream:BTC:trade",
            {
                "exchange_ts": str(ts),
                "trade_id": "t1",
                "price": "65000.5",
                "qty": "0.25",
                "side": "BUY",
            },
        )
        trades = load_recent_trades(redis_ops, "BTC")
        assert len(trades) == 1
        assert trades[0]["price"] == 65000.5
        assert trades[0]["size"] == 0.25

    def test_skips_entries_with_missing_price_or_qty(self, redis_ops) -> None:
        redis_ops.stream_add("hl:stream:BTC:trade", {"exchange_ts": "123", "side": "BUY"})
        trades = load_recent_trades(redis_ops, "BTC")
        assert trades == []
