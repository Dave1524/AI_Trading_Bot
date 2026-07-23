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
    # A4 — net-of-fee AVG per (setup_id, regime); None when the group has no net
    # rows (pre-A2 / shadow). None-preserving so the UI renders "net n/a", never a
    # false 0.0. Fee-in-R drag = avg_realized_R − avg_net_realized_R (UI-derived).
    avg_net_realized_R: float | None = None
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


# ---------------------------------------------------------------------------
# M3.3 — Per-strategy risk-contribution view
# ---------------------------------------------------------------------------


class RiskContributionRow(BaseModel):
    """One row of the per-strategy risk-contribution table (M3.3).

    ``setup_id`` is the strategy key. When ``hl:executor:positions`` has no
    ``setup_id`` field on the position record the service degrades to per-symbol
    rather than fabricate a setup_id. ``family`` and ``weight`` come from the
    published AllocationConfig (m3-0 floor defaults when the key is absent).

    VaR estimate uses the simple-var formula (label as estimate):
        var_usd ≈ open_notional_usd × volatility_R × risk_pct
    This is a transparent, deterministic per-strategy risk proxy; no third-party
    statistical library required.

    ``liq_dist_pct`` = min stop-proximity across open positions for this key:
        abs(mark − stop) / mark × 100
    Smaller = closer to the stop (more danger-colored in the UI).
    Zero when no stop price is set on the position.
    """

    setup_id: str
    family: str
    weight: float  # from AllocationConfig.weight_for (1.0 floor)
    volatility_R: float  # sample stddev of recent realized_R for this setup
    risk_pct: float  # avg risk per trade (0..1)
    var_usd: float  # simple-var estimate (open_notional × volatility_R × risk_pct)
    concentration_pct: float  # this setup's share of total open notional (0..100)
    liq_dist_pct: float  # min stop-proximity across open positions (0..100)


class RiskContributionResponse(BaseModel):
    """Risk-contribution view payload (M3.3).

    ``rows`` is empty when there are no open positions or no journal data.
    Fail-safe: any backend error → empty rows, HTTP 200 (mirrors scorecard_service).
    ``portfolio_var_usd`` is the sum of per-row var_usd (a rough portfolio estimate).
    ``total_open_notional_usd`` is the sum of notionalUsd across all open positions.
    ``as_of_ts`` is the wall-clock ms when the snapshot was assembled.
    ``variant`` mirrors the journal arm used for volatility/risk metrics.
    """

    rows: list[RiskContributionRow]
    portfolio_var_usd: float
    total_open_notional_usd: float
    as_of_ts: int
    variant: str
