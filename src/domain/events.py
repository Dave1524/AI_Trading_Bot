"""Canonical domain event dataclasses for Hyperliquid market data."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from domain.types import Symbol, Money, Side, Timeframe


@dataclass
class Trade:
    """A single public trade execution on the exchange."""

    exchange_ts: int    # ms epoch from exchange
    market: Symbol
    side: Side
    price: Money
    qty: float
    trade_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "exchange_ts": self.exchange_ts,
            "market": self.market,
            "side": self.side.value,
            "price": self.price,
            "qty": self.qty,
            "trade_id": self.trade_id,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Trade:
        return cls(
            exchange_ts=int(d["exchange_ts"]),
            market=d["market"],
            side=Side(d["side"]),
            price=float(d["price"]),
            qty=float(d["qty"]),
            trade_id=d["trade_id"],
        )


@dataclass
class L2Book:
    """Level-2 order book snapshot."""

    exchange_ts: int
    market: Symbol
    bids: list[list[float]]   # [[price, size], ...] best-first
    asks: list[list[float]]   # [[price, size], ...] best-first

    def to_dict(self) -> dict[str, Any]:
        return {
            "exchange_ts": self.exchange_ts,
            "market": self.market,
            "bids": self.bids,
            "asks": self.asks,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> L2Book:
        return cls(
            exchange_ts=int(d["exchange_ts"]),
            market=d["market"],
            bids=[[float(p), float(s)] for p, s in d["bids"]],
            asks=[[float(p), float(s)] for p, s in d["asks"]],
        )


@dataclass
class Candle:
    """OHLCV candle for a given timeframe."""

    exchange_ts: int    # open time ms epoch
    market: Symbol
    timeframe: Timeframe
    open: Money
    high: Money
    low: Money
    close: Money
    volume: float
    trades: int         # number of trades in this candle

    def to_dict(self) -> dict[str, Any]:
        return {
            "exchange_ts": self.exchange_ts,
            "market": self.market,
            "timeframe": self.timeframe.value,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "trades": self.trades,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Candle:
        return cls(
            exchange_ts=int(d["exchange_ts"]),
            market=d["market"],
            timeframe=Timeframe(d["timeframe"]),
            open=float(d["open"]),
            high=float(d["high"]),
            low=float(d["low"]),
            close=float(d["close"]),
            volume=float(d["volume"]),
            trades=int(d["trades"]),
        )


@dataclass
class Funding:
    """Perpetual funding rate event."""

    exchange_ts: int
    market: Symbol
    funding_rate: float   # e.g. 0.0001 = 0.01% per 8h
    premium: float        # mark price minus index price

    def to_dict(self) -> dict[str, Any]:
        return {
            "exchange_ts": self.exchange_ts,
            "market": self.market,
            "funding_rate": self.funding_rate,
            "premium": self.premium,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Funding:
        return cls(
            exchange_ts=int(d["exchange_ts"]),
            market=d["market"],
            funding_rate=float(d["funding_rate"]),
            premium=float(d["premium"]),
        )


@dataclass
class OI:
    """Open interest snapshot, optionally enriched with activeAssetCtx fields."""

    exchange_ts: int
    market: Symbol
    open_interest: float    # in base asset units
    funding_rate: float | None = None   # perpetual funding rate (e.g. 0.0001 per 8h)
    mark_px: float | None = None        # mark price from exchange
    oracle_px: float | None = None      # oracle/index price from exchange

    def to_dict(self) -> dict[str, Any]:
        return {
            "exchange_ts": self.exchange_ts,
            "market": self.market,
            "open_interest": self.open_interest,
            "funding_rate": self.funding_rate,
            "mark_px": self.mark_px,
            "oracle_px": self.oracle_px,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> OI:
        funding = d.get("funding_rate")
        mark = d.get("mark_px")
        oracle = d.get("oracle_px")
        return cls(
            exchange_ts=int(d["exchange_ts"]),
            market=d["market"],
            open_interest=float(d["open_interest"]),
            funding_rate=float(funding) if funding is not None else None,
            mark_px=float(mark) if mark is not None else None,
            oracle_px=float(oracle) if oracle is not None else None,
        )


@dataclass
class Fill:
    """A fill on one of our own orders."""

    exchange_ts: int
    market: Symbol
    side: Side
    price: Money
    qty: float
    fee: Money    # fee paid in USD
    order_id: str
    trade_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "exchange_ts": self.exchange_ts,
            "market": self.market,
            "side": self.side.value,
            "price": self.price,
            "qty": self.qty,
            "fee": self.fee,
            "order_id": self.order_id,
            "trade_id": self.trade_id,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Fill:
        return cls(
            exchange_ts=int(d["exchange_ts"]),
            market=d["market"],
            side=Side(d["side"]),
            price=float(d["price"]),
            qty=float(d["qty"]),
            fee=float(d["fee"]),
            order_id=d["order_id"],
            trade_id=d["trade_id"],
        )


@dataclass
class OrderAck:
    """Acknowledgement received from the exchange after placing an order."""

    exchange_ts: int
    market: Symbol
    order_id: str
    side: Side
    price: Money
    qty: float
    status: str         # "open", "filled", "cancelled", "rejected"
    error: str | None   # None if no error

    def to_dict(self) -> dict[str, Any]:
        return {
            "exchange_ts": self.exchange_ts,
            "market": self.market,
            "order_id": self.order_id,
            "side": self.side.value,
            "price": self.price,
            "qty": self.qty,
            "status": self.status,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> OrderAck:
        return cls(
            exchange_ts=int(d["exchange_ts"]),
            market=d["market"],
            order_id=d["order_id"],
            side=Side(d["side"]),
            price=float(d["price"]),
            qty=float(d["qty"]),
            status=d["status"],
            error=d.get("error"),
        )
