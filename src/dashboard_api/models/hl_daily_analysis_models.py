"""Response models for the HL end-of-day trade-analysis endpoint.

camelCase to match HLDailyPerformanceResponse (this card sits beside the Day-PnL
pill and is consumed by the same frontend). Money + per-setup/per-symbol PnL are
sourced from the daily-performance accounting (closed trades, fee-aware); the
R-multiple / hold-time / exit-reason block is sourced from the hl_trade_journal
live arm, where realized_R is authoritative. The two sources cover the same
Amsterdam day window, so ``summary.trades`` (money, closed) and ``rMultiple.count``
(journal, live) may differ slightly — that is expected, not a bug.
"""

from __future__ import annotations

from pydantic import BaseModel

HLAccountingSource = str  # "exchange" | "estimated" | "mixed"


class HLDailyAnalysisSummary(BaseModel):
    netPnlUsd: float
    grossPnlUsd: float
    totalFeesUsd: float
    fundingUsd: float
    trades: int
    wins: int
    losses: int
    winRate: float
    source: HLAccountingSource


class RMultipleDistribution(BaseModel):
    """realized_R distribution over the day's live journal trades."""

    count: int
    avg: float
    min: float
    max: float
    median: float


class StopBreakdown(BaseModel):
    """Exit-reason rollup answering 'time stops vs entry stops' explicitly.

    entryStop = the original protective stop (stop_hit); timeStop = the duration
    stop (time_stop); trailStop = ratchet/breakeven/trailing stops; the rest split
    out target hits, strategy reversals, operator closes, and everything else.
    """

    entryStop: int
    timeStop: int
    trailStop: int
    target: int
    reversal: int
    manual: int
    other: int


class GroupPnl(BaseModel):
    """One bucket of a PnL breakdown (by symbol or by setup), USD-denominated."""

    key: str
    trades: int
    netPnlUsd: float
    winRate: float


class HLDailyAnalysisResponse(BaseModel):
    date: str
    timezone: str
    dayStartMs: int
    dayEndMs: int
    generatedAtMs: int
    summary: HLDailyAnalysisSummary
    rMultiple: RMultipleDistribution
    sharpe: float
    # A4 — net-of-fee R block. Built from the day's ``net_realized_R`` (rows with a
    # net value only), so it is the honest daily-read headline. All optional with
    # None defaults: pre-A4 frozen snapshots still validate, and a day with no net
    # rows (pre-backfill) renders "net n/a" rather than a false 0.0.
    #   rMultipleNet — net realized_R distribution (None when 0 net rows)
    #   sharpeNet     — sharpe of the net R series (None when <2 net rows)
    #   feeDragR      — avg fee drag in R = mean(gross) − mean(net) over paired rows
    rMultipleNet: RMultipleDistribution | None = None
    sharpeNet: float | None = None
    feeDragR: float | None = None
    avgHoldSec: float
    exitReasons: dict[str, int]
    stopBreakdown: StopBreakdown
    bySetup: list[GroupPnl]
    bySymbol: list[GroupPnl]
