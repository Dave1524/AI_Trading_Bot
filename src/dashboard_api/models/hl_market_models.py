"""HL market-data response models — candles, order book, top bar, market snapshot.

Field naming uses camelCase identifiers (legal Python, matches the existing wire
shape 1:1 — no alias config required).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class HLCandle(BaseModel):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


class HLCandleResponse(BaseModel):
    symbol: str
    timeframe: str
    candles: list[HLCandle]
    count: int
    lastUpdated: int


class HLOrderBookLevel(BaseModel):
    price: float
    size: float
    total: float


class HLOrderBook(BaseModel):
    bids: list[HLOrderBookLevel]
    asks: list[HLOrderBookLevel]
    spread: float | None
    spreadBps: float | None
    lastUpdated: int | None


class HLRecentTrade(BaseModel):
    id: str
    price: float
    size: float
    side: str
    timestamp: int


class HLTopBarState(BaseModel):
    symbol: str
    price: float | None
    oraclePrice: float | None
    change24hPct: float | None
    change24hUsd: float | None
    high24h: float | None
    low24h: float | None
    volume24h: float | None
    openInterest: float | None
    fundingRate: float | None
    mode: Literal["paper", "live"]
    automationStatus: str


class HLMarketSnapshot(BaseModel):
    symbol: str
    lastPrice: float | None
    spreadBps: float | None
    l2Imbalance: float | None
    vwap1m: float | None
    ema20: float | None
    ema50: float | None
    updatedTs: int | None
