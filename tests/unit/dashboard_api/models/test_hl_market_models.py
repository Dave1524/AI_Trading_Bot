"""Tests for HL market response models — candle, order book, snapshot."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from dashboard_api.models.hl_market_models import (
    HLCandle,
    HLCandleResponse,
    HLMarketSnapshot,
    HLOrderBook,
    HLOrderBookLevel,
    HLRecentTrade,
    HLTopBarState,
)


_VALID_CANDLE = {
    "time": 1710000000000,
    "open": 65100.0,
    "high": 65300.0,
    "low": 65050.0,
    "close": 65250.0,
    "volume": 128.4,
}

_VALID_BOOK_LEVEL = {"price": 65250.0, "size": 1.2, "total": 1.2}


class TestHLCandle:
    def test_parses_valid_candle(self) -> None:
        candle = HLCandle.model_validate(_VALID_CANDLE)
        assert candle.time == 1710000000000
        assert candle.close == 65250.0

    def test_round_trip(self) -> None:
        assert HLCandle.model_validate(_VALID_CANDLE).model_dump() == _VALID_CANDLE

    def test_rejects_missing_required(self) -> None:
        bad = dict(_VALID_CANDLE)
        del bad["close"]
        with pytest.raises(ValidationError):
            HLCandle.model_validate(bad)


class TestHLCandleResponse:
    def test_parses_valid_response(self) -> None:
        payload = {
            "symbol": "BTC",
            "timeframe": "1m",
            "candles": [_VALID_CANDLE],
            "count": 1,
            "lastUpdated": 1710000600000,
        }
        response = HLCandleResponse.model_validate(payload)
        assert response.symbol == "BTC"
        assert response.count == 1
        assert response.candles[0].close == 65250.0

    def test_empty_candles_list(self) -> None:
        payload = {
            "symbol": "BTC",
            "timeframe": "5m",
            "candles": [],
            "count": 0,
            "lastUpdated": 1710000600000,
        }
        response = HLCandleResponse.model_validate(payload)
        assert response.candles == []


class TestHLOrderBookLevel:
    def test_parses_valid_level(self) -> None:
        level = HLOrderBookLevel.model_validate(_VALID_BOOK_LEVEL)
        assert level.price == 65250.0
        assert level.size == 1.2
        assert level.total == 1.2


class TestHLOrderBook:
    def test_parses_book_with_levels(self) -> None:
        payload = {
            "bids": [_VALID_BOOK_LEVEL],
            "asks": [{"price": 65251.0, "size": 1.0, "total": 1.0}],
            "spread": 1.0,
            "spreadBps": 0.15,
            "lastUpdated": 1710000000100,
        }
        book = HLOrderBook.model_validate(payload)
        assert book.bids[0].price == 65250.0
        assert book.spread == 1.0
        assert book.spreadBps == 0.15

    def test_empty_book(self) -> None:
        payload = {
            "bids": [],
            "asks": [],
            "spread": None,
            "spreadBps": None,
            "lastUpdated": None,
        }
        book = HLOrderBook.model_validate(payload)
        assert book.bids == []
        assert book.spread is None


class TestHLRecentTrade:
    def test_parses_trade(self) -> None:
        payload = {
            "id": "t-1",
            "price": 65250.5,
            "size": 0.25,
            "side": "buy",
            "timestamp": 1710000000200,
        }
        trade = HLRecentTrade.model_validate(payload)
        assert trade.id == "t-1"
        assert trade.side == "buy"


class TestHLTopBarState:
    def test_parses_top_bar(self) -> None:
        payload = {
            "symbol": "BTC",
            "price": 65250.0,
            "oraclePrice": 65240.0,
            "change24hPct": 1.5,
            "change24hUsd": 950.0,
            "high24h": 65300.0,
            "low24h": 64500.0,
            "volume24h": 128.4,
            "openInterest": 1200.0,
            "fundingRate": 0.00012,
            "mode": "paper",
            "automationStatus": "active",
        }
        bar = HLTopBarState.model_validate(payload)
        assert bar.price == 65250.0
        assert bar.mode == "paper"

    def test_nullable_fields(self) -> None:
        payload = {
            "symbol": "BTC",
            "price": None,
            "oraclePrice": None,
            "change24hPct": None,
            "change24hUsd": None,
            "high24h": None,
            "low24h": None,
            "volume24h": None,
            "openInterest": None,
            "fundingRate": None,
            "mode": "paper",
            "automationStatus": "halted",
        }
        bar = HLTopBarState.model_validate(payload)
        assert bar.price is None
        assert bar.automationStatus == "halted"


class TestHLMarketSnapshot:
    def test_parses_snapshot(self) -> None:
        payload = {
            "symbol": "BTC",
            "lastPrice": 65250.0,
            "spreadBps": 2.8,
            "l2Imbalance": 0.24,
            "vwap1m": 65190.0,
            "ema20": 65180.0,
            "ema50": 65170.0,
            "updatedTs": 1710000000000,
        }
        market = HLMarketSnapshot.model_validate(payload)
        assert market.lastPrice == 65250.0
        assert market.ema20 == 65180.0
        assert market.model_dump() == payload
