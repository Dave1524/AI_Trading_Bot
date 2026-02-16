"""SPEC-003: Loss limits — daily, consecutive, drawdown."""

from contracts import TradeLog
from contracts.enums import TradeOutcome


def daily_loss_pct(trade_logs: list[TradeLog]) -> float:
    """Sum of pnl_pct for all trades (negative = loss)."""
    return sum(t.pnl_pct for t in trade_logs)


def daily_loss_exceeded(
    trade_logs_24h: list[TradeLog],
    daily_loss_cap_pct: float,
) -> bool:
    """True if daily loss (sum of pnl_pct) >= cap (e.g. 3% -> 0.03)."""
    total = daily_loss_pct(trade_logs_24h)
    return total <= -daily_loss_cap_pct


def consecutive_loss_count(trade_logs: list[TradeLog]) -> int:
    """Count trailing consecutive losses (most recent first in list)."""
    count = 0
    for t in trade_logs:
        if t.outcome == TradeOutcome.LOSS:
            count += 1
        else:
            break
    return count


def consecutive_loss_cooldown_active(
    trade_logs_15min: list[TradeLog],
    threshold_count: int,
) -> bool:
    """True if >= threshold_count consecutive losses in window (e.g. 5)."""
    return consecutive_loss_count(trade_logs_15min) >= threshold_count


def drawdown_24h_pct(trade_logs_24h: list[TradeLog]) -> float:
    """24h rolling loss as positive fraction (e.g. 0.05 = 5% drawdown)."""
    total = daily_loss_pct(trade_logs_24h)
    return -total if total < 0 else 0.0


def drawdown_exceeded(
    trade_logs_24h: list[TradeLog],
    drawdown_circuit_breaker: float,
) -> bool:
    """True if 24h rolling loss > circuit breaker (e.g. 5% -> 0.05)."""
    return drawdown_24h_pct(trade_logs_24h) > drawdown_circuit_breaker
