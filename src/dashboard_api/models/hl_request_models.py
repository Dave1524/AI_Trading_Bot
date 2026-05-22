"""HL dashboard request bodies.

Field naming uses camelCase identifiers (legal Python, matches the existing wire
shape 1:1 — no alias config required).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class HLOrderRequest(BaseModel):
    symbol: str
    side: Literal["buy", "sell"]
    orderType: Literal["market", "limit"]
    size: float = Field(gt=0)
    leverage: float = Field(default=1.0, gt=0)
    mode: Literal["paper", "live"] = "paper"
    limitPrice: float | None = Field(default=None, gt=0)
