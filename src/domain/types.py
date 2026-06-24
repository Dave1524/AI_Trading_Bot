"""Typed primitives for the Hyperliquid domain layer."""

from __future__ import annotations

from enum import Enum

# Simple type aliases — documentation only, no runtime enforcement
Symbol = str    # e.g. "BTC", "ETH"
Money = float   # USD price or amount
Bps = float     # basis points


class Side(str, Enum):
    """Order / trade side."""

    LONG = "LONG"
    SHORT = "SHORT"


class Timeframe(str, Enum):
    """Supported OHLCV timeframes."""

    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"
