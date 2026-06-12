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
    # "incomplete" = the log claims an exit (exit_reason) but lacks exit_ts/exit_px,
    # so its PnL is unknowable — bucketed apart from real open positions.
    status: Literal["open", "closed", "incomplete"]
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
    """Money sums and win/loss counts cover CLOSED trades only; open and
    data-incomplete rows are surfaced as counts so an entry fee on a live
    position can never read as a day loss (2026-06-12 counting fix)."""

    netPnlUsd: float
    grossPnlUsd: float
    totalFeesUsd: float
    builderFeesUsd: float
    fundingUsd: float
    trades: int
    wins: int
    losses: int
    # Gross (pre-fee) outcome counts — a grossWins > wins gap shows how many
    # scratch winners the estimated fees flipped to net losses.
    grossWins: int = 0
    grossLosses: int = 0
    openTrades: int = 0
    incompleteTrades: int = 0
    source: HLAccountingSource


class HLDailyPerformanceResponse(BaseModel):
    date: str
    timezone: str
    dayStartMs: int
    dayEndMs: int
    summary: HLPerformanceSummary
    trades: list[HLPerformanceTrade]
