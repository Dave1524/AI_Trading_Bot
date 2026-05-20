"""Canonical domain event Pydantic models for Hyperliquid market data."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from domain.types import Symbol, Money, Side, Timeframe


class Trade(BaseModel):
    """A single public trade execution on the exchange."""

    model_config = ConfigDict(frozen=True)

    exchange_ts: int    # ms epoch from exchange
    market: Symbol
    side: Side
    price: Money
    qty: float
    trade_id: str


class L2Book(BaseModel):
    """Level-2 order book snapshot."""

    model_config = ConfigDict(frozen=True)

    exchange_ts: int
    market: Symbol
    bids: list[list[float]]   # [[price, size], ...] best-first
    asks: list[list[float]]   # [[price, size], ...] best-first


class Candle(BaseModel):
    """OHLCV candle for a given timeframe."""

    model_config = ConfigDict(frozen=True)

    exchange_ts: int    # open time ms epoch
    market: Symbol
    timeframe: Timeframe
    open: Money
    high: Money
    low: Money
    close: Money
    volume: float
    trades: int         # number of trades in this candle


class Funding(BaseModel):
    """Perpetual funding rate event."""

    model_config = ConfigDict(frozen=True)

    exchange_ts: int
    market: Symbol
    funding_rate: float   # e.g. 0.0001 = 0.01% per 8h
    premium: float        # mark price minus index price


class OI(BaseModel):
    """Open interest snapshot, optionally enriched with activeAssetCtx fields."""

    model_config = ConfigDict(frozen=True)

    exchange_ts: int
    market: Symbol
    open_interest: float                # in base asset units
    funding_rate: float | None = None   # perpetual funding rate (e.g. 0.0001 per 8h)
    mark_px: float | None = None        # mark price from exchange
    oracle_px: float | None = None      # oracle/index price from exchange


class Fill(BaseModel):
    """A fill on one of our own orders."""

    model_config = ConfigDict(frozen=True)

    exchange_ts: int
    market: Symbol
    side: Side
    price: Money
    qty: float
    fee: Money    # fee paid in USD
    order_id: str
    trade_id: str


class OrderAck(BaseModel):
    """Acknowledgement received from the exchange after placing an order."""

    model_config = ConfigDict(frozen=True)

    exchange_ts: int
    market: Symbol
    order_id: str
    side: Side
    price: Money
    qty: float
    status: str                 # "open", "filled", "cancelled", "rejected"
    error: str | None = None    # None if no error
