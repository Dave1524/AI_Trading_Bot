#!/usr/bin/env python
"""Strategy backtest CLI (Phase 1 — Yahoo/OHLC pattern research).

Loads a registered strategy by ``setup_id``, replays it through the full HL
pipeline over real OHLC from yfinance, writes R-tagged trades to
``hl_trade_journal`` (``variant=bt_yahoo``), and prints a metrics summary.

Example:
    python scripts/run_backtest.py --strategy hl_v_reversal --source yahoo \\
        --symbols BTC-USD --start 2018-01-01 --end 2024-12-31 \\
        --interval 1d --capital 10000
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from backtest import reports
from backtest.pipeline_backtester import PipelineBacktester, default_backtest_config
from backtest.yahoo_source import YahooDataSource
from storage import hl_fills_repo
from storage.database import DatabaseManager

_DEFAULT_DB = "data/hl_trading.db"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PolyScalper HL strategy backtest (Phase 1).")
    parser.add_argument("--strategy", required=True, help="registered setup_id (e.g. hl_v_reversal)")
    parser.add_argument("--source", default="yahoo", choices=["yahoo"], help="data source")
    parser.add_argument("--symbols", required=True, help="yfinance ticker (e.g. BTC-USD)")
    parser.add_argument("--start", required=True, help="ISO start date (e.g. 2018-01-01)")
    parser.add_argument("--end", required=True, help="ISO end date (e.g. 2024-12-31)")
    parser.add_argument("--interval", default="1d", help="yfinance interval (1d / 1h / ...)")
    parser.add_argument("--capital", type=float, default=10_000.0, help="starting capital USD")
    parser.add_argument(
        "--taker-fee-bps", type=float, default=None,
        help="per-leg taker fee in bps (default: preset 2.5/leg ≈ 5 bps round trip)",
    )
    parser.add_argument(
        "--slippage-bps", type=float, default=None,
        help="per-leg slippage in bps (default: preset 0.0; ~3.5/leg → ~12 bps round trip "
             "with the 2.5 fee, the live cost floor)",
    )
    parser.add_argument("--variant", default="bt_yahoo", help="journal variant tag")
    parser.add_argument("--db", default=_DEFAULT_DB, help="SQLite path for the trade journal")
    parser.add_argument("--report", action="store_true", help="print the equity-curve report")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    source = YahooDataSource(
        symbol=args.symbols, start=args.start, end=args.end, interval=args.interval
    )
    db = DatabaseManager(args.db)
    hl_fills_repo.initialize_journal(db)
    backtester = PipelineBacktester(
        config=_build_config(args),
        capital_usd=args.capital,
        variant=args.variant,
    )
    result = backtester.run(args.strategy, source, db=db)
    _print_summary(args, backtester, result)
    if args.report:
        print(reports.render_report(reports.compute_metrics(result)))
    return 0


def _build_config(args: argparse.Namespace) -> dict:
    """Preset overlaid with any explicit cost knobs (cost-honest research runs)."""
    config = default_backtest_config(bar_interval=args.interval)
    if args.taker_fee_bps is not None:
        config["taker_fee_bps"] = args.taker_fee_bps
    if args.slippage_bps is not None:
        config["slippage_bps"] = args.slippage_bps
    return config


def _print_summary(args: argparse.Namespace, backtester: PipelineBacktester, result) -> None:
    metrics = reports.compute_metrics(result)
    final_equity = float(result.equity_curve.iloc[-1])
    net_pnl = final_equity - args.capital
    config = _build_config(args)
    fee_bps = float(config["taker_fee_bps"])
    slippage_bps = float(config["slippage_bps"])
    round_trip_bps = 2.0 * (fee_bps + slippage_bps)
    print(
        f"Backtest {args.strategy} on {args.symbols} {args.interval} "
        f"[{args.start} → {args.end}] variant={args.variant}\n"
        f"  cost:        {fee_bps:.2f} fee + {slippage_bps:.2f} slip bps/leg "
        f"→ {round_trip_bps:.1f} bps round trip\n"
        f"  trades:      {backtester.closed_trades}\n"
        f"  win rate:    {metrics.win_rate:.2%}\n"
        f"  expectancy:  {metrics.expectancy:.2f} USD/trade\n"
        f"  Sharpe:      {metrics.sharpe:.3f}\n"
        f"  max DD:      {metrics.max_dd:.2%}\n"
        f"  total R:     {backtester.total_r:+.2f}\n"
        f"  net P&L:     {net_pnl:+.2f} USD  (capital {args.capital:.0f} → {final_equity:.2f})"
    )


if __name__ == "__main__":
    raise SystemExit(main())
