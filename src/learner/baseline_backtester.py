"""SPEC-006: Baseline backtester — synthetic binary outcomes from BTC/ETH 1m (AC-03)."""

from contracts import TradeLog, TradeOutcome
from .data_generator import (
    BULL,
    BEAR,
    VOLATILE,
    generate_1m_bars,
    bars_to_binary_outcomes,
    outcomes_to_trade_logs,
)


def run_baseline_backtest(
    n_bars: int = 500,
    regimes: tuple[str, ...] = (BULL, BEAR, VOLATILE),
    seed: int = 42,
) -> dict:
    """Run baseline backtester across regimes. Returns metrics dict.

    AC-03: synthetic binary outcomes from BTC/ETH 1m, no Polymarket dumps.
    """
    all_logs: list[TradeLog] = []
    for regime in regimes:
        bars = generate_1m_bars(n_bars // len(regimes), regime=regime, seed=seed + ord(regime[0]))
        outcomes = bars_to_binary_outcomes(bars)
        logs = outcomes_to_trade_logs(outcomes, market_id=f"synthetic_{regime}")
        all_logs.extend(logs)

    resolved = [t for t in all_logs if t.filled and t.outcome != TradeOutcome.ABSTAIN]
    if not resolved:
        return {"n_trades": 0, "win_rate": 0.0, "total_pnl_pct": 0.0}

    wins = sum(1 for t in resolved if t.outcome == TradeOutcome.WIN)
    total_pnl = sum(t.pnl_pct for t in resolved)
    return {
        "n_trades": len(resolved),
        "win_rate": wins / len(resolved),
        "total_pnl_pct": total_pnl,
    }
