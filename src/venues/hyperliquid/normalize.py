"""normalize_message — convert raw Hyperliquid WS messages to canonical domain events."""

from __future__ import annotations

import time
from typing import Union

from domain import Trade, L2Book, Candle, OI, Side, Timeframe

_INTERVAL_TO_TIMEFRAME: dict[str, Timeframe] = {
    "1m": Timeframe.M1,
    "5m": Timeframe.M5,
    "15m": Timeframe.M15,
    # HTF intervals — used by the startup HTF candle backfill (candle_from_snapshot_row).
    # The WS feed only subscribes to 1m; these never arrive on the live socket.
    "1h": Timeframe.H1,
    "4h": Timeframe.H4,
    "1d": Timeframe.D1,
}

_HL_SIDE_MAP: dict[str, Side] = {
    "B": Side.LONG,   # Buy  = LONG
    "A": Side.SHORT,  # Ask/Sell = SHORT
}


def normalize_message(raw: dict) -> Union[list, Trade, L2Book, Candle, OI, None]:
    """
    Convert raw Hyperliquid WS message to canonical domain event.

    Channel routing:
      "trades"         → list[Trade] (all items in data list; None if empty)
      "l2Book"         → L2Book
      "candle"         → Candle (timeframe from data["i"] via _INTERVAL_TO_TIMEFRAME)
      "activeAssetCtx" → OI (open_interest from data["ctx"]["openInterest"])
      "bbo"            → None  (no domain type; consumer uses l2Book instead)
      "pong"           → None  (heartbeat)
      anything else    → None

    All field parsing wrapped in try/except (KeyError, ValueError, TypeError, IndexError) → None.
    exchange_ts for OI: int(time.time() * 1000) — not present in activeAssetCtx message.
    """
    channel = raw.get("channel")
    if channel in ("pong", "bbo") or channel is None:
        return None

    try:
        if channel == "trades":
            return _normalize_trade(raw)
        elif channel == "l2Book":
            return _normalize_l2book(raw)
        elif channel == "candle":
            return _normalize_candle(raw)
        elif channel == "activeAssetCtx":
            return _normalize_oi(raw)
        else:
            return None
    except (KeyError, ValueError, TypeError, IndexError):
        return None


def _normalize_trade(raw: dict) -> list[Trade] | None:
    data = raw["data"]
    if not data:
        return None
    return [
        Trade(
            exchange_ts=int(item["time"]),
            market=item["coin"],
            side=_HL_SIDE_MAP[item["side"]],
            price=float(item["px"]),
            qty=float(item["sz"]),
            trade_id=str(item["tid"]),
        )
        for item in data
    ]


def _normalize_l2book(raw: dict) -> L2Book:
    data = raw["data"]
    levels = data["levels"]
    bids = [[float(e["px"]), float(e["sz"])] for e in levels[0]]
    asks = [[float(e["px"]), float(e["sz"])] for e in levels[1]]
    return L2Book(
        exchange_ts=int(data["time"]),
        market=data["coin"],
        bids=bids,
        asks=asks,
    )


def _candle_from_data(data: dict) -> Candle:
    """Map a raw candle payload (t/s/i/o/h/l/c/v/n) to a Candle. exchange_ts = `t`."""
    return Candle(
        exchange_ts=int(data["t"]),
        market=data["s"],
        timeframe=_INTERVAL_TO_TIMEFRAME[data["i"]],
        open=float(data["o"]),
        high=float(data["h"]),
        low=float(data["l"]),
        close=float(data["c"]),
        volume=float(data["v"]),
        trades=int(data["n"]),
    )


def _normalize_candle(raw: dict) -> Candle:
    return _candle_from_data(raw["data"])


def candle_from_snapshot_row(row: dict) -> Candle:
    """Map a /info ``candleSnapshot`` row to a Candle.

    Rows share the WS candle ``data`` shape, so the same mapper applies. The extra
    ``T`` (close ms) a row carries is not part of Candle; callers use it to drop the
    still-forming bar before replaying history into the feature engine.
    """
    return _candle_from_data(row)


def _normalize_oi(raw: dict) -> OI:
    data = raw["data"]
    ctx = data["ctx"]

    funding_rate = None
    mark_px = None
    oracle_px = None
    try:
        funding_rate = float(ctx["funding"])
    except (KeyError, ValueError, TypeError):
        pass
    try:
        mark_px = float(ctx["markPx"])
    except (KeyError, ValueError, TypeError):
        pass
    try:
        oracle_px = float(ctx["oraclePx"])
    except (KeyError, ValueError, TypeError):
        pass

    return OI(
        exchange_ts=int(time.time() * 1000),
        market=data["coin"],
        open_interest=float(ctx["openInterest"]),
        funding_rate=funding_rate,
        mark_px=mark_px,
        oracle_px=oracle_px,
    )
