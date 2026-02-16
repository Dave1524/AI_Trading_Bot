"""STRAT-005 FR-07: Daily trades count vs cap."""

from contracts import DailyTradesMetric


def compute_daily_trades_metric(
    daily_trades_count: int,
    daily_trade_cap: int,
) -> DailyTradesMetric:
    """target_met = count <= cap."""
    return DailyTradesMetric(
        daily_trades_count=daily_trades_count,
        daily_trade_cap=daily_trade_cap,
        target_met=daily_trades_count <= daily_trade_cap,
    )
