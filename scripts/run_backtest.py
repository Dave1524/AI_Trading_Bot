#!/usr/bin/env python
"""Strategy backtest CLI — Yahoo/OHLC research (Track B) or HL-archive replay (Track A).

Loads a registered strategy by ``setup_id``, replays it through the full HL
pipeline, writes R-tagged trades to ``hl_trade_journal`` (research variant), and
prints a metrics summary.

  --source yahoo   (default) — real OHLC from yfinance, microstructure gates OFF
                   (no order book). Phase-1 pattern research. variant=bt_yahoo.
  --source archive — the recorded HL event archive (trade/l2book/candle/oi under
                   --data-dir), microstructure gates ON with real L2 imbalance +
                   funding. Phase-2 Track-A fidelity. variant=bt_trackA.
  --source hl      — HL-native perp OHLC via the public candleSnapshot endpoint,
                   microstructure gates OFF (mirrors yahoo; Track-A A1). HL perp
                   history reaches ~2023 only. Cost honesty: pass --slippage-bps 3.5
                   (→ 12 bps round trip with the 2.5 fee). variant=bt_hl.

Running the SAME archive window under each source quantifies the approximation
error of the gates-OFF OHLC proxy vs the as-deployed gated path.

Examples:
    python scripts/run_backtest.py --strategy hl_v_reversal --source yahoo \\
        --symbols BTC-USD --start 2018-01-01 --end 2024-12-31 --interval 1d

    python scripts/run_backtest.py --strategy hl_v_reversal --source archive \\
        --symbols BTC --start 2026-03-22 --end 2026-03-22 --data-dir data/raw

    python scripts/run_backtest.py --strategy hl_ewmac --source hl \\
        --symbols BTC --start 2023-01-01 --end 2026-07-01 --slippage-bps 3.5
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from backtest import reports, run_metrics
from backtest.archive_source import ArchiveDataSource
from backtest.hl_source import HLCandleSource
from backtest.pipeline_backtester import (
    PipelineBacktester,
    default_archive_config,
    default_backtest_config,
)
from backtest.yahoo_source import YahooDataSource
from storage import hl_fills_repo
from storage.database import DatabaseManager
from strategy import registry

_DEFAULT_DB = "data/hl_trading.db"
# Archive candles are 1m (as-deployed cadence); yfinance/HL OHLC research defaults daily.
_DEFAULT_INTERVAL = {"yahoo": "1d", "archive": "1m", "hl": "1d"}
_DEFAULT_VARIANT = {"yahoo": "bt_yahoo", "archive": "bt_trackA", "hl": "bt_hl"}
# One owner for the supported source modes. The list used to appear three times
# (argparse ``choices`` plus both dicts above), so adding a source could leave it
# selectable but with no interval or variant default. Deriving the choices means
# a new mode is unselectable until both dicts know about it, and the P4 coverage
# test asserts the two dicts agree.
_SOURCE_CHOICES = tuple(_DEFAULT_INTERVAL)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PolyScalper HL strategy backtest.")
    parser.add_argument("--strategy", required=True, help="registered setup_id (e.g. hl_v_reversal)")
    parser.add_argument("--source", default="yahoo", choices=list(_SOURCE_CHOICES),
                        help="data source")
    parser.add_argument("--symbols", required=True,
                        help="yahoo: ticker (BTC-USD); archive/hl: HL coin, single recommended (BTC)")
    parser.add_argument("--start", required=True, help="ISO start date (e.g. 2026-03-22)")
    parser.add_argument("--end", required=True, help="ISO end date (e.g. 2026-03-22)")
    parser.add_argument("--interval", default=None,
                        help="bar interval (default: yahoo=1d, archive=1m); must match "
                             "the strategy's registered bar_interval")
    parser.add_argument("--allow-interval-mismatch", action="store_true",
                        help="replay a strategy at an interval other than the one it "
                             "registers (measures a different strategy than trades live)")
    parser.add_argument("--data-dir", default="data/raw",
                        help="archive root: {data_dir}/{stream}/{symbol}/{date}.jsonl.gz")
    parser.add_argument("--capital", type=float, default=10_000.0, help="starting capital USD")
    parser.add_argument(
        "--taker-fee-bps", type=float, default=None,
        help="per-leg taker fee in bps (default: preset 2.5/leg ≈ 5 bps round trip)",
    )
    parser.add_argument(
        "--slippage-bps", type=float, default=None,
        help="per-leg slippage in bps (default: yahoo 0.0, archive 3.5/leg → 12 bps "
             "round trip with the 2.5 fee, the live cost floor)",
    )
    parser.add_argument("--variant", default=None,
                        help="journal variant tag (default: yahoo=bt_yahoo, archive=bt_trackA)")
    parser.add_argument("--gates-off", action="store_true",
                        help="force require_microstructure_gates=False (the gates-OFF/OHLC-only "
                             "proxy for the Track-A approximation-error comparison)")
    parser.add_argument(
        "--exit-style", default="ratchet", choices=["ratchet", "frozen"],
        help="stop management once a tp_split ladder is present: ratchet (default, "
             "matches live: stop -> entry after TP1, -> TP(k-1) after TPk, then "
             "Chandelier-trail the runner) or frozen (stop never moves from entry-time level)",
    )
    parser.add_argument("--db", default=_DEFAULT_DB, help="SQLite path for the trade journal")
    parser.add_argument("--report", action="store_true", help="print the equity-curve report")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    error = _validate_strategy(args.strategy)
    if error is not None:
        print(error)
        return 1
    interval = args.interval or _DEFAULT_INTERVAL[args.source]
    # Runs before the DB/source/manifest exist, like _validate_strategy: an
    # impossible run must leave no 'running' row claiming to be a result.
    error = _validate_interval(args.strategy, interval, allow_mismatch=args.allow_interval_mismatch)
    if error is not None:
        print(error)
        return 1
    variant = args.variant or _DEFAULT_VARIANT[args.source]
    db = DatabaseManager(args.db)
    hl_fills_repo.initialize_journal(db)
    backtester = PipelineBacktester(
        config=_build_config(args, interval),
        capital_usd=args.capital,
        variant=variant,
    )
    result = backtester.run(args.strategy, _build_source(args, interval), db=db)
    _print_summary(args, interval, variant, backtester, result, db)
    if args.report:
        print(reports.render_report(reports.compute_metrics(result)))
    return 0


def _validate_strategy(setup_id: str) -> str | None:
    """None when ``setup_id`` is registered, else the operator-facing error (P6).

    Runs FIRST in ``main`` so an unknown strategy costs nothing: no journal
    database is created, no source is constructed (Yahoo/HL would reach the
    network), and above all no ``backtest_runs`` manifest is minted. Without it
    the failure still happened — but as a traceback out of ``StrategyAdapter``,
    after the DB file already existed.
    """
    registered = sorted(meta.setup_id for meta in registry.list_registered())
    if setup_id in registered:
        return None
    return (
        f"ERROR: unknown --strategy {setup_id!r}. "
        f"Registered strategies: {', '.join(registered)}"
    )


def _validate_interval(
    setup_id: str, interval: str, *, allow_mismatch: bool = False
) -> str | None:
    """None when ``interval`` matches the strategy's REGISTERED cadence (P6/PR-28).

    ``hl_range_reversion`` registers ``bar_interval="1d"`` while ``--source
    archive`` defaults to ``1m``; nothing reconciled the two, so the default
    invocation replayed a daily strategy against minute bars and reported 75
    trades in a single day at a 97.33% win rate and +$6,682 on $10k. That is a
    cadence artifact presented as an edge — the same "manufactures an edge that
    isn't there" failure the fill model exists to prevent, reached by a different
    route.

    Shares ``_validate_strategy``'s seam and ordering: it runs AFTER that check,
    because an unregistered ``setup_id`` has no cadence to reconcile against and
    would raise a confusing lookup error instead of the operator-facing message.
    ``allow_mismatch`` is the deliberate escape hatch — an explicit override is
    fine, silence is not.
    """
    if allow_mismatch:
        return None
    registered = registry.get_meta(setup_id).bar_interval
    if interval == registered:
        return None
    return (
        f"ERROR: --interval {interval!r} contradicts the cadence "
        f"{setup_id!r} registers ({registered!r}). Replaying a {registered} "
        f"strategy on {interval} bars measures a different strategy than the one "
        "that would trade live. Pass --interval "
        f"{registered}, or --allow-interval-mismatch to override deliberately."
    )


def _build_source(args: argparse.Namespace, interval: str):
    """The event feed for the chosen source."""
    if args.source == "archive":
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
        return ArchiveDataSource(
            data_dir=args.data_dir,
            symbols=symbols,
            start_date=date.fromisoformat(args.start),
            end_date=date.fromisoformat(args.end),
        )
    if args.source == "hl":
        return HLCandleSource(
            symbol=args.symbols, start=args.start, end=args.end, interval=interval
        )
    return YahooDataSource(
        symbol=args.symbols, start=args.start, end=args.end, interval=interval
    )


def _build_config(args: argparse.Namespace, interval: str) -> dict:
    """Source preset overlaid with any explicit cost knobs (cost-honest runs)."""
    if args.source == "archive":
        config = default_archive_config(bar_interval=interval)
    else:  # yahoo + hl: OHLC-only presets, microstructure gates OFF
        config = default_backtest_config(bar_interval=interval)
    if args.taker_fee_bps is not None:
        config["taker_fee_bps"] = args.taker_fee_bps
    if args.slippage_bps is not None:
        config["slippage_bps"] = args.slippage_bps
    if args.gates_off:
        config["require_microstructure_gates"] = False
    config["exit_style"] = args.exit_style
    return config


def _print_summary(
    args: argparse.Namespace, interval: str, variant: str,
    backtester: PipelineBacktester, result, db: DatabaseManager,
) -> None:
    """Print the run's summary — the ONE place the in-process simulator (``result``)
    and the DB-side run_metrics service meet (HL PR-25 slice 2 / P3, disposition
    site 5). ``backtester.total_r`` is printed clearly labelled GROSS/observational
    — it is the one truly-gross field in this codebase, never a stand-in for the
    net headline the rest of this block reports. ``require_clean_revision=False``:
    a dev run from an uncommitted/unclean tree is normal usage here (unlike the §5
    promotion gate, which refuses it) — an unknown/dirty revision instead prints a
    loud warning line (B-DIRTY) so it is impossible to miss, not silently dropped.
    """
    metrics = reports.compute_metrics(result)
    final_equity = float(result.equity_curve.iloc[-1])
    net_pnl = final_equity - args.capital
    config = _build_config(args, interval)
    fee_bps = float(config["taker_fee_bps"])
    slippage_bps = float(config["slippage_bps"])
    round_trip_bps = 2.0 * (fee_bps + slippage_bps)
    gates = "ON" if config.get("require_microstructure_gates") else "OFF"

    run_metrics_summary = run_metrics.load_completed_run_metrics(
        db, backtester.run_id, variant=variant, require_clean_revision=False
    )
    # Three-way reconciliation: this run's DB-side Σnet_pnl_usd against the
    # in-process simulator's own equity delta — the two independent producers
    # scripts/run_backtest.py exists to bring together (framing correction #3).
    run_metrics.reconcile(
        run_metrics_summary, final_equity_usd=final_equity, capital_usd=args.capital
    )

    dirty_line = ""
    if not run_metrics_summary.provenance_clean:
        dirty_line = (
            f"\n  provenance:  {run_metrics_summary.code_revision} — DIRTY, not promotable"
        )

    print(
        f"Backtest {args.strategy} on {args.symbols} {interval} ({args.source}, "
        f"gates {gates}, exit_style={args.exit_style}) "
        f"[{args.start} → {args.end}] variant={variant} run_id={backtester.run_id}\n"
        f"  cost:        {fee_bps:.2f} fee + {slippage_bps:.2f} slip bps/leg "
        f"→ {round_trip_bps:.1f} bps round trip\n"
        f"  trades:      {backtester.closed_trades}\n"
        f"  win rate:    {metrics.win_rate:.2%}\n"
        f"  expectancy:  {metrics.expectancy:.2f} USD/trade\n"
        f"  Sharpe:      {metrics.sharpe:.3f}\n"
        f"  max DD:      {metrics.max_dd:.2%}\n"
        f"  total R (GROSS, observational — NOT the promotion series): "
        f"{backtester.total_r:+.2f}\n"
        f"  net P&L:     {net_pnl:+.2f} USD  (capital {args.capital:.0f} → {final_equity:.2f})\n"
        f"  exec model:  {run_metrics_summary.execution_model_version}  "
        f"{_render_assumption_flags(run_metrics_summary.assumption_flags)}"
        f"{dirty_line}"
    )


def _render_assumption_flags(flags: dict) -> str:
    """P7: surface the run's OHLC/gap uncertainty rather than hiding it.

    Reported, never applied — an affected trade is NOT discarded or "corrected".
    An empty dict prints explicitly, so 'this run had none' cannot be confused
    with 'the counters never reached the CLI'.
    """
    if not flags:
        return "(no assumption flags recorded)"
    return " ".join(f"{name}={count}" for name, count in sorted(flags.items()))


if __name__ == "__main__":
    raise SystemExit(main())
