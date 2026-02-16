"""STRAT-005: Success metrics data contracts."""

from dataclasses import dataclass


@dataclass
class WinRateMetric:
    """Win rate vs break-even over period (FR-01, AC-01)."""
    period_start: float
    period_end: float
    trades_count: int
    wins_count: int
    win_rate_pct: float
    break_even_rate_pct: float
    target_met: bool


@dataclass
class ProfitabilityMetric:
    """Net P&L after all costs over period (FR-02, AC-02)."""
    period: str  # e.g. "first_30_days"
    net_pnl_usd: float
    total_costs_usd: float
    target_met: bool


@dataclass
class CostPerTradeMetric:
    """Rolling 7-day average cost per trade in USD (FR-03, AC-03)."""
    rolling_7d_avg_usd: float
    llm_cost_usd: float
    gas_cost_usd: float
    target_met: bool  # < $0.005


@dataclass
class LearningImprovementMetric:
    """Win rate delta vs baseline after 500+ trades (FR-04, AC-04)."""
    baseline_win_rate_pct: float
    current_win_rate_pct: float
    delta_pct: float
    trades_count_since_baseline: int
    target_met: bool  # +2% over baseline


@dataclass
class ReliabilityMetric:
    """Pre-live gate: zero unrecoverable errors in 100 simulated trades (FR-05, AC-05)."""
    simulated_trades_count: int
    unrecoverable_errors_count: int
    gate_passed: bool


@dataclass
class DailyTradesMetric:
    """Daily trades count vs cap (FR-07)."""
    daily_trades_count: int
    daily_trade_cap: int
    target_met: bool  # count <= cap
