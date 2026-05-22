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
