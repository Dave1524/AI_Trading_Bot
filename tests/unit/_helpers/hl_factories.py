"""Shared HL domain-event factories for unit tests."""

from __future__ import annotations

import time

from domain.events import Candle, L2Book, OI
from domain.types import Timeframe


def make_candle(
    symbol: str,
    ts_ms: int,
    close: float = 100.0,
    *,
    open_: float | None = None,
    high: float | None = None,
    low: float | None = None,
    volume: float = 100.0,
    trades: int = 10,
    timeframe: Timeframe = Timeframe.M1,
) -> Candle:
    return Candle(
        exchange_ts=ts_ms,
        market=symbol,
        timeframe=timeframe,
        open=close if open_ is None else open_,
        high=(close + 1.0) if high is None else high,
        low=(close - 1.0) if low is None else low,
        close=close,
        volume=volume,
        trades=trades,
    )


def make_l2book(
    symbol: str,
    ts_ms: int | None = None,
    *,
    bids: list[list[float]],
    asks: list[list[float]],
) -> L2Book:
    if ts_ms is None:
        ts_ms = int(time.time() * 1000)
    return L2Book(exchange_ts=ts_ms, market=symbol, bids=bids, asks=asks)


def make_oi(
    symbol: str,
    ts_ms: int,
    *,
    funding_rate: float,
    mark_px: float,
    oracle_px: float,
    open_interest: float = 1_000.0,
) -> OI:
    return OI(
        exchange_ts=ts_ms,
        market=symbol,
        open_interest=open_interest,
        funding_rate=funding_rate,
        mark_px=mark_px,
        oracle_px=oracle_px,
    )
