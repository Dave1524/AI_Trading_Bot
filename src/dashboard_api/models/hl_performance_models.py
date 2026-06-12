"""HL daily performance response models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


HLAccountingSource = Literal["exchange", "estimated", "mixed"]


class HLPerformanceLeg(BaseModel):
    kind: Literal["entry", "tp", "exit", "funding"]
    label: str
    ts: int
    px: float | None
    size: float | None
    grossPnlUsd: float
    feeUsd: float
    fundingUsd: float
    netPnlUsd: float
    source: HLAccountingSource


class HLPerformanceTrade(BaseModel):
    tradeId: str
    symbol: str
    side: Literal["long", "short"]
    status: Literal["open", "closed"]
    entryTs: int
    entryPx: float
    size: float
    setupId: str | None
    exitTs: int | None
    exitPx: float | None
    exitReason: str | None
    grossPnlUsd: float
    feeUsd: float
    builderFeeUsd: float
    fundingUsd: float
    netPnlUsd: float
    realizedR: float | None
    source: HLAccountingSource
    legs: list[HLPerformanceLeg]


class HLPerformanceSummary(BaseModel):
    netPnlUsd: float
    grossPnlUsd: float
    totalFeesUsd: float
    builderFeesUsd: float
    fundingUsd: float
    trades: int
    wins: int
    losses: int
    source: HLAccountingSource


class HLDailyPerformanceResponse(BaseModel):
    date: str
    timezone: str
    dayStartMs: int
    dayEndMs: int
    summary: HLPerformanceSummary
    trades: list[HLPerformanceTrade]
