"""STRAT-005 FR-05, AC-05: Pre-live gate — zero unrecoverable errors in 100 simulated trades."""

from contracts import ReliabilityMetric

RELIABILITY_MIN_TRADES = 100


def compute_reliability_metric(
    simulated_trades_count: int,
    unrecoverable_errors_count: int,
) -> ReliabilityMetric:
    """Gate passed only if unrecoverable_errors_count == 0 and simulated_trades_count >= 100."""
    gate_passed = (
        unrecoverable_errors_count == 0 and simulated_trades_count >= RELIABILITY_MIN_TRADES
    )
    return ReliabilityMetric(
        simulated_trades_count=simulated_trades_count,
        unrecoverable_errors_count=unrecoverable_errors_count,
        gate_passed=gate_passed,
    )
