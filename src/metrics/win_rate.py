"""STRAT-005 FR-01, AC-01: Win rate vs break-even over 1,000+ trades."""

from contracts import TradeLog, WinRateMetric
from edge_model.break_even import p_break_even

MIN_TRADES_WIN_RATE = 1000


def compute_win_rate_metric(
    logs: list[TradeLog],
    period_start: float,
    period_end: float,
    payoff_fraction: float,
) -> WinRateMetric:
    """Compute win rate metric; target_met only if trades_count >= 1000 and win_rate > break_even."""
    n = len(logs)
    if n == 0:
        return WinRateMetric(
            period_start=period_start,
            period_end=period_end,
            trades_count=0,
            wins_count=0,
            win_rate_pct=0.0,
            break_even_rate_pct=0.0,
            target_met=False,
        )
    wins = sum(1 for t in logs if t.outcome.value == "win")
    win_rate = wins / n
    avg_cost_bps = sum(t.expected_cost_bps for t in logs) / n
    break_even_rate = p_break_even(avg_cost_bps, payoff_fraction)
    break_even_rate_pct = break_even_rate * 100.0
    win_rate_pct = win_rate * 100.0
    target_met = n >= MIN_TRADES_WIN_RATE and win_rate > break_even_rate
    return WinRateMetric(
        period_start=period_start,
        period_end=period_end,
        trades_count=n,
        wins_count=wins,
        win_rate_pct=win_rate_pct,
        break_even_rate_pct=break_even_rate_pct,
        target_met=target_met,
    )
