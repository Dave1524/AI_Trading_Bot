"""Response models for the HL trade-journal summary endpoint (SPEC-009 S7).

Field names use snake_case to match the SQLite aggregation rows 1:1 (no alias
config required), consistent with HLFillRow in hl_account_models.py.
"""

from __future__ import annotations

from pydantic import BaseModel


class SetupExpectancy(BaseModel):
    setup_id: str
    count: int
    avg_realized_R: float
    avg_mae_R: float
    avg_mfe_R: float
    win_rate: float


class RegimeExpectancy(BaseModel):
    regime: str
    count: int
    avg_realized_R: float
    avg_mae_R: float
    avg_mfe_R: float
    win_rate: float = 0.0  # additive (M2.1); default keeps old callers unchanged


class JournalSummary(BaseModel):
    by_setup: list[SetupExpectancy]
    by_regime: list[RegimeExpectancy]
    total_trades: int
    since_ts: int | None


class ScorecardRow(BaseModel):
    """One (setup_id, regime) cell of the 4-pillar strategy scorecard (M2.1).

    Pillars: 1=risk/trade (avg_risk_pct / avg_risk_usd), 2=win_rate,
    3=risk:reward (avg_win_R / avg_loss_R / rr_ratio + mae/mfe support),
    4=sample size (count). The trailing ComputedMetrics block (equity_R,
    avg_realized_R, sharpe, sortino, maxdd, risk_score) is derived off the
    critical path in scorecard_service from the ordered realized_R series.
    ``regime`` is the close-time regime (KNOWN DEBT, see M2.1 fork B); 'unknown'
    when the row had a NULL regime. snake_case to match SQLite 1:1.
    """

    setup_id: str
    regime: str
    # pillar 1 — risk per trade
    avg_risk_pct: float
    avg_risk_usd: float
    # pillar 2 — win rate
    win_rate: float
    # pillar 3 — risk:reward
    avg_win_R: float
    avg_loss_R: float
    rr_ratio: float
    avg_mae_R: float
    avg_mfe_R: float
    # pillar 4 — sample size
    count: int
    # ComputedMetrics (off-path, from ordered realized_R series)
    equity_R: float
    avg_realized_R: float
    sharpe: float
    sortino: float
    maxdd: float
    risk_score: float


class ScorecardResponse(BaseModel):
    """Strategy scorecard payload — one ScorecardRow per (setup_id, regime).

    ``variant`` selects the journal arm: 'live' is the main paper-execution path
    (NOT real money) and the default; 'shadow_trail' is the counterfactual arm;
    'all' spans both. Pre-2026-06-12 rows have ~10x understated realized_R
    (R-unit cutover) — callers should pass since_ts to scope to the current paper
    session rather than silently aggregate across the cutover.
    """

    rows: list[ScorecardRow]
    total_trades: int
    since_ts: int | None
    variant: str
