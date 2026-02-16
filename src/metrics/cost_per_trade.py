"""STRAT-005 FR-03, AC-03: Rolling 7-day average cost per trade < $0.005."""

from contracts import TradeLog, CostPerTradeMetric

COST_PER_TRADE_TARGET_USD = 0.005


def compute_cost_per_trade_metric(logs: list[TradeLog]) -> CostPerTradeMetric:
    """Rolling 7d: (sum gas_usd + llm_usd) / trades in window; target_met iff avg < $0.005."""
    if not logs:
        return CostPerTradeMetric(
            rolling_7d_avg_usd=0.0,
            llm_cost_usd=0.0,
            gas_cost_usd=0.0,
            target_met=False,
        )
    total_gas = sum(t.gas_usd for t in logs)
    total_llm = sum(t.llm_usd for t in logs)
    n = len(logs)
    avg_usd = (total_gas + total_llm) / n
    target_met = avg_usd < COST_PER_TRADE_TARGET_USD
    return CostPerTradeMetric(
        rolling_7d_avg_usd=avg_usd,
        llm_cost_usd=total_llm,
        gas_cost_usd=total_gas,
        target_met=target_met,
    )
