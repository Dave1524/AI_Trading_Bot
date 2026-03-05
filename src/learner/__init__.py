"""SPEC-006: Meta-Learner — weight updates, Monte Carlo, circuit breaker, baseline backtester."""

from .weight_updater import compute_weight_update, compute_per_setup_weight_updates
from .monte_carlo_runner import run_monte_carlo
from .circuit_breaker import circuit_breaker_triggered, should_revert
from .data_generator import generate_1m_bars, bars_to_binary_outcomes, outcomes_to_trade_logs
from .baseline_backtester import run_baseline_backtest

__all__ = [
    "compute_weight_update",
    "compute_per_setup_weight_updates",
    "run_monte_carlo",
    "circuit_breaker_triggered",
    "should_revert",
    "generate_1m_bars",
    "bars_to_binary_outcomes",
    "outcomes_to_trade_logs",
    "run_baseline_backtest",
]
