"""HL account-domain response models — position, orders, account state, fills.

Field naming uses camelCase identifiers for terminal-facing fields and snake_case
for the SQLite-backed HLFillRow (matches the existing wire shape 1:1 — no alias
config required).

HLAccountResponse references HLSystemStatus from hl_terminal_models.py. The
late-import + model_rebuild at the bottom keeps the cycle resolvable in either
load order.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, RootModel


class HLPositionState(BaseModel):
    symbol: str
    side: str
    size: float
    entryPrice: float
    markPrice: float
    unrealizedPnlUsd: float
    unrealizedPnlPct: float
    marginUsedUsd: float
    leverage: float
    lastUpdated: int
    source: str
    # Slice A managed read path — all optional so a flat/legacy snapshot still validates.
    stopPx: float | None = None
    targetPx: float | None = None
    rDistance: float | None = None
    lifecycle: str | None = None
    openedAtMs: int | None = None
    peakMarkPx: float | None = None
    tradeId: str | None = None
    atrAtEntry: float | None = None
    maeR: float | None = None
    mfeR: float | None = None
    regimeAtEntry: str | None = None
    timeStopSec: float | None = None
    # TP ladder — the full scale-out plan so the terminal renders every rung, not just
    # TP1. Without these declared, Pydantic strips them and the operator never sees
    # TP2/runner (managed_fields emits them; the wire model must keep them).
    tpTargetsPx: list[float] | None = None
    tpFractions: list[float] | None = None
    tranchesFilled: int | None = None
    runnerFraction: float | None = None
    setupId: str | None = None
    confidence: float | None = None
    # Derived display (distances only — never the engine's decisions).
    initialRiskUsd: float | None = None
    rMultiple: float | None = None
    stopDistancePct: float | None = None
    stopDistanceR: float | None = None
    targetDistancePct: float | None = None
    targetDistanceR: float | None = None
    trailActive: bool | None = None
    liqPx: float | None = None


class HLOpenOrder(BaseModel):
    orderId: str
    symbol: str
    side: Literal["buy", "sell"]
    orderType: Literal["market", "limit"]
    size: float
    leverage: float
    mode: Literal["paper", "live"]
    limitPrice: float | None
    status: str
    createdAt: int
    updatedAt: int
    executedPrice: float | None
    source: str


class HLOpenOrdersResponse(BaseModel):
    orders: list[HLOpenOrder]
    count: int


class HLAccountState(BaseModel):
    symbol: str
    paperMode: bool
    liveModeEnabled: bool
    equityUsd: float
    availableUsd: float
    marginUsedUsd: float
    unrealizedPnlUsd: float
    realizedPnlUsd: float
    openPositionCount: int
    killSwitchActive: bool
    automationStatus: str


class HLAccountResponse(BaseModel):
    account: HLAccountState
    position: HLPositionState | None
    systemStatus: "HLSystemStatus"


class HLFillRow(BaseModel):
    id: int | None
    trade_id: str
    ts: int
    symbol: str
    side: str
    size: float
    fill_px: float
    slippage_bps: float
    setup_id: str
    confidence: float
    exchange_ts: int
    capital_usd: float
    pnl_usd: float | None
    gross_pnl_usd: float | None = None
    fee_usd: float | None = None
    builder_fee_usd: float | None = None
    funding_usd: float | None = None
    net_pnl_usd: float | None = None
    accounting_source: str | None = None
    fee_token: str | None = None
    exchange_tid: str | None = None
    exchange_oid: str | None = None
    exchange_hash: str | None = None
    crossed: int | None = None
    liquidity_role: str | None = None
    raw_payload_json: str | None = None
    created_at: float
    pre_trade_context: str | None
    pre_trade_score: float | None
    pre_trade_blocked: int
    pre_trade_block_reason: str | None


class HLFillsResponse(RootModel[list[HLFillRow]]):
    pass


class HLFillsSummaryBySymbol(BaseModel):
    symbol: str
    fills: int
    avg_slip: float | None
    pnl: float | None


class HLFillsSummaryBySetup(BaseModel):
    setup_id: str
    fills: int
    avg_slip: float | None
    pnl: float | None


class HLFillsSummary(BaseModel):
    total_fills: int
    avg_slippage_bps: float | None
    total_pnl_usd: float | None
    by_symbol: list[HLFillsSummaryBySymbol]
    by_setup: list[HLFillsSummaryBySetup]


from dashboard_api.models.hl_terminal_models import HLSystemStatus  # noqa: E402

HLAccountResponse.model_rebuild()
