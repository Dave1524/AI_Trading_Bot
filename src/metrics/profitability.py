"""STRAT-005 FR-02, AC-02: Net P&L after all costs in first 30 days live."""

from contracts import TradeLog, ProfitabilityMetric

# Use fixed notional per trade for USD PnL when size is relative (e.g. % of capital)
DEFAULT_NOTIONAL_PER_TRADE_USD = 1.0


def compute_profitability_metric(
    logs: list[TradeLog],
    period: str,
    notional_per_trade_usd: float = DEFAULT_NOTIONAL_PER_TRADE_USD,
) -> ProfitabilityMetric:
    """Compute net PnL and total costs; target_met only if net_pnl_usd > 0."""
    if not logs:
        return ProfitabilityMetric(
            period=period,
            net_pnl_usd=0.0,
            total_costs_usd=0.0,
            target_met=False,
        )
    # PnL: pnl_pct is e.g. 0.01 or -0.01; scale by size or notional
    net_pnl_usd = sum(t.pnl_pct * t.size * notional_per_trade_usd for t in logs)
    total_costs_usd = sum(t.gas_usd + t.llm_usd for t in logs)
    net_after_costs = net_pnl_usd - total_costs_usd
    target_met = net_after_costs > 0
    return ProfitabilityMetric(
        period=period,
        net_pnl_usd=net_pnl_usd,
        total_costs_usd=total_costs_usd,
        target_met=target_met,
    )
