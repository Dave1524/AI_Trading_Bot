"""Trade-log response models."""

from pydantic import BaseModel


class TradeRow(BaseModel):
    trade_id: str
    market_id: str
    direction: str
    size: float
    outcome: str
    pnl_pct: float
    timestamp_placed: float
    timestamp_fill: float | None = None
    expected_cost_bps: float
    realized_cost_bps: float
    order_intent: str
    filled: bool
    setup_id: str | None = None
    exit_reason_code: str | None = None
    gas_usd: float | None = None
    llm_usd: float | None = None
    market_slug: str | None = None


class MarketSummaryRow(BaseModel):
    market_slug: str
    trade_count: int
    win_rate: float
    total_pnl_usdc: float
    avg_pnl_usdc: float


class SetupSummaryRow(BaseModel):
    setup_id: str
    trade_count: int
    win_rate: float
    total_pnl_usdc: float
    avg_pnl_usdc: float


class ExitReasonRow(BaseModel):
    exit_reason_code: str
    count: int
    total_pnl_usdc: float


class ExitReasonsResponse(BaseModel):
    exit_reasons: list[ExitReasonRow]


class TradeListResponse(BaseModel):
    items: list[TradeRow]
    total: int
    offset: int
    limit: int


class TradeContextResponse(BaseModel):
    trade_id: str
    hypothesis_ids: list[str] = []
    narrative_bias: float | None = None
    learner_weights: dict[str, float] | None = None
    ts_open: float
    market_slug: str
