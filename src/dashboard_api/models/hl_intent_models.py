"""Manual-intent request/response models (Phase 3 Slice C).

Field naming uses camelCase identifiers to match the existing HL wire shape.
Kept in lockstep with the Zod schemas in ``frontend/schemas/hyperliquid.ts``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class HLPartialCloseRequest(BaseModel):
    """pct of the open position to close; 1.0 routes to a full close."""

    pct: float = Field(gt=0, le=1)


class HLStopIntentRequest(BaseModel):
    """Either ``breakeven`` (engine computes entry ± 0.1·ATR) or an explicit ``stopPx``."""

    breakeven: bool = False
    stopPx: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _breakeven_or_px(self) -> "HLStopIntentRequest":
        if not self.breakeven and self.stopPx is None:
            raise ValueError("either breakeven or stopPx is required")
        return self


class HLTargetIntentRequest(BaseModel):
    """New take-profit level; 0 = clear the target (trail-only)."""

    targetPx: float = Field(ge=0)


class HLIntentHandle(BaseModel):
    """Returned by every intent POST — the UI polls the ack with this id."""

    intentId: str
    symbol: str
    action: str
    status: Literal["pending"] = "pending"


class HLIntentAck(BaseModel):
    """Latest executor ack for a symbol (last-wins; match on intentId)."""

    intentId: str | None = None
    action: str | None = None
    status: Literal["pending", "applied", "rejected", "none"]
    reason: str | None = None
    tsMs: int | None = None
