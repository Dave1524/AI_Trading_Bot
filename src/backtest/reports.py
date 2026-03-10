"""Summary metrics and plain-text reporting for backtest runs."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from backtest.simulator import SimResult


@dataclass
class BacktestMetrics:
    sharpe: float
    sortino: float
    max_dd: float
    win_rate: float
    expectancy: float
    turnover: float
    capacity_proxy: float


def compute_metrics(sim_result: SimResult) -> BacktestMetrics:
    equity = sim_result.equity_curve.astype(float)
    returns = equity.pct_change().dropna()
    if returns.empty:
        returns = pd.Series([0.0], dtype=float)

    mean_return = float(returns.mean())
    std_return = float(returns.std(ddof=0))
    downside = returns[returns < 0.0]
    downside_std = float(downside.std(ddof=0)) if not downside.empty else 0.0

    sharpe = 0.0 if std_return == 0.0 else mean_return / std_return * (len(returns) ** 0.5)
    sortino = 0.0 if downside_std == 0.0 else mean_return / downside_std * (len(returns) ** 0.5)

    running_peak = equity.cummax()
    drawdown = (equity / running_peak) - 1.0
    max_dd = abs(float(drawdown.min())) if not drawdown.empty else 0.0

    closed_trades = sim_result.trade_ledger[sim_result.trade_ledger["realized_pnl_usd"] != 0.0]
    if closed_trades.empty:
        win_rate = 0.0
        expectancy = 0.0
    else:
        pnl = closed_trades["realized_pnl_usd"].astype(float)
        win_rate = float((pnl > 0.0).mean())
        expectancy = float(pnl.mean())

    notional = (
        sim_result.trade_ledger["filled_qty"].fillna(0.0).astype(float)
        * sim_result.trade_ledger["avg_fill_px"].fillna(0.0).astype(float)
    ).sum()
    avg_equity = float(equity.mean()) if not equity.empty else 0.0
    turnover = 0.0 if avg_equity == 0.0 else float(notional / avg_equity)

    fill_ratios = []
    if not sim_result.trade_ledger.empty:
        requested = sim_result.trade_ledger["requested_qty"].replace(0.0, pd.NA).astype(float)
        filled = sim_result.trade_ledger["filled_qty"].astype(float)
        fill_ratios = (filled / requested).dropna()
    capacity_proxy = float(fill_ratios.mean()) if len(fill_ratios) else 0.0

    return BacktestMetrics(
        sharpe=sharpe,
        sortino=sortino,
        max_dd=max_dd,
        win_rate=win_rate,
        expectancy=expectancy,
        turnover=turnover,
        capacity_proxy=capacity_proxy,
    )


def generate(sim_result: SimResult) -> BacktestMetrics:
    """Compute metrics, print the report to stdout, and return BacktestMetrics."""
    metrics = compute_metrics(sim_result)
    print(render_report(metrics))
    return metrics


def render_report(metrics: BacktestMetrics) -> str:
    return (
        "Backtest Report\n"
        f"Sharpe: {metrics.sharpe:.4f}\n"
        f"Sortino: {metrics.sortino:.4f}\n"
        f"Max drawdown: {metrics.max_dd:.4%}\n"
        f"Win rate: {metrics.win_rate:.2%}\n"
        f"Expectancy: {metrics.expectancy:.4f} USD\n"
        f"Turnover: {metrics.turnover:.4f}\n"
        f"Capacity proxy: {metrics.capacity_proxy:.4f}"
    )
