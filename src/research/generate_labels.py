"""CLI: generate the net-of-fee labeled dataset (RESEARCH-001 Spike).

Research-only (§9). Lives under ``src/research/`` — NOT ``scripts/`` — because the
isolation test forbids ``scripts/`` from importing ``research``. Run with src on the path.

Two source families share the one LOCKED ``LabelGenerator`` (source-agnostic):

  Track-A — the as-deployed archive (microstructure gates ON), the faithful population::

    PYTHONPATH=src python -m research.generate_labels \\
        --strategy hl_trend_continuation --symbols BTC \\
        --start 2026-03-22 --end 2026-04-30 --data-dir data/raw \\
        --out data/research/labels_trackA.jsonl

  Track-B — a low-cost OHLC API (gates OFF), the larger gates-OFF superset that lets the
  H2 meta-label test run locally (no VPS archive, no L2, no OOM)::

    PYTHONPATH=src python -m research.generate_labels \\
        --source binance --symbols BTC --interval 1m \\
        --start 2024-01-01 --end 2024-06-01 \\
        --out data/research/labels_trackB.jsonl

Both replay ``source.events()`` → ``LabelGenerator`` → ``write_jsonl``, then print
entries-found / rows-written / label balance and a **DSR-power sufficiency check** — the
cadence-sized Minimum Track Record Length (:mod:`research.sample_sufficiency`, ADR-007 §3)
that replaced the cadence-blind ``>= 3000`` floor. The label cost is the labeler's LOCKED 12 bps regardless of
source — only the entry population differs (gates-OFF superset on Track B). Track-B runs
also drop a sidecar ``*.manifest.json`` recording provider/symbol/population so a consumer
can never mistake the gates-OFF superset for the as-deployed Track-A set
(``variant=bt_trackB`` is the in-row seam). The canonical ``data/hl_trading.db`` is never
touched — the only outputs are the JSONL artifact (+ manifest).
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from statistics import fmean

from backtest.archive_source import ArchiveDataSource
from backtest.pipeline_backtester import default_archive_config, default_backtest_config
from research.clean_candle_source import CleanCandleSource
from research.label_generator import LabelGenerator
from research.label_row import LabeledRow
from research.label_writer import write_jsonl
from research.ohlc_source import OHLCCandleSource
from research.sample_sufficiency import SufficiencyFloor, min_sufficient_trades

_DEFAULT_OUT = "data/research/labels_trackA.jsonl"
_DEFAULT_CACHE_DIR = "data/research/cache"
_TRACK_A_VARIANT = "bt_trackA"
_TRACK_B_VARIANT = "bt_trackB"
_OHLC_SOURCES = ("binance", "hl-candle")
_GATES_OFF_POPULATION = "gates-OFF superset (Track-B)"


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    source, config, variant = _build_run(args)
    generator = LabelGenerator(strategy_id=args.strategy, config=config, variant=variant)
    rows = generator.generate(source)
    written = write_jsonl(rows, args.out, drop_censored=True)
    if args.source in _OHLC_SOURCES:
        _write_manifest(args, variant, written)
    print(_summary(args, variant, rows, written))
    return 0


# ---------------------------------------------------------------------------
# Run assembly — Track-A archive (gates ON) vs Track-B OHLC API (gates OFF)
# ---------------------------------------------------------------------------

def _build_run(args: argparse.Namespace) -> tuple[object, dict, str]:
    if args.source == "archive":
        return _archive_run(args)
    return _ohlc_run(args)


def _archive_run(args: argparse.Namespace) -> tuple[object, dict, str]:
    source = CleanCandleSource(
        ArchiveDataSource(
            data_dir=args.data_dir,
            symbols=[s.strip() for s in args.symbols.split(",") if s.strip()],
            start_date=date.fromisoformat(args.start),
            end_date=date.fromisoformat(args.end),
        )
    )
    return source, default_archive_config(bar_interval=args.interval), args.variant


def _ohlc_run(args: argparse.Namespace) -> tuple[object, dict, str]:
    source = OHLCCandleSource(
        provider=args.provider or args.source,
        symbol=_single_symbol(args.symbols),
        start=args.start,
        end=args.end,
        interval=args.interval,
        cache_dir=args.cache_dir,
    )
    config = default_backtest_config(bar_interval=args.interval)
    variant = _TRACK_B_VARIANT if args.variant == _TRACK_A_VARIANT else args.variant
    return source, config, variant


def _single_symbol(symbols: str) -> str:
    """OHLC providers are single-symbol — the first ``--symbols`` entry wins."""
    first = next((s.strip() for s in symbols.split(",") if s.strip()), "")
    if not first:
        raise ValueError("--symbols must name at least one symbol")
    return first


# ---------------------------------------------------------------------------
# CLI args + reporting
# ---------------------------------------------------------------------------

def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="RESEARCH-001 net-of-fee label generation (Track-A archive | Track-B OHLC API)."
    )
    parser.add_argument("--strategy", default="hl_trend_continuation", help="registered setup_id")
    parser.add_argument("--symbols", required=True, help="symbol(s); single recommended (BTC)")
    parser.add_argument("--start", required=True, help="ISO start (YYYY-MM-DD[THH:MM:SS])")
    parser.add_argument("--end", required=True, help="ISO end (YYYY-MM-DD[THH:MM:SS])")
    parser.add_argument("--interval", default="1m", help="bar interval (default 1m)")
    parser.add_argument(
        "--source", default="archive", choices=["archive", *_OHLC_SOURCES],
        help="archive (Track-A, gates ON) | binance|hl-candle (Track-B OHLC API, gates OFF)",
    )
    parser.add_argument(
        "--provider", default=None,
        help="OHLC provider override (defaults to --source for binance/hl-candle)",
    )
    parser.add_argument("--data-dir", default="data/raw",
                        help="archive root: {data_dir}/{stream}/{symbol}/{date}.jsonl.gz")
    parser.add_argument("--cache-dir", default=_DEFAULT_CACHE_DIR,
                        help="OHLC raw-response cache dir (Track-B)")
    parser.add_argument("--variant", default=_TRACK_A_VARIANT,
                        help="artifact variant tag (OHLC sources default to bt_trackB)")
    parser.add_argument("--out", default=_DEFAULT_OUT, help="output JSONL path under data/research/")
    return parser.parse_args(argv)


def _write_manifest(args: argparse.Namespace, variant: str, written: int) -> None:
    """Sidecar manifest so the gates-OFF superset is never mistaken for Track-A (AC6)."""
    manifest = {
        "provider": args.provider or args.source,
        "symbol": _single_symbol(args.symbols),
        "source": args.source,
        "interval": args.interval,
        "start": args.start,
        "end": args.end,
        "variant": variant,
        "population": _GATES_OFF_POPULATION,
        "rows_written": written,
    }
    path = Path(args.out).with_suffix(".manifest.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _summary(args: argparse.Namespace, variant: str, rows: list[LabeledRow], written: int) -> str:
    complete = [r for r in rows if r.complete]
    censored = len(rows) - len(complete)
    wins = sum(1 for r in complete if r.y == 1)
    losses = len(complete) - wins
    floor = _sufficiency_floor(args.interval, complete)
    return (
        f"Label generation {args.strategy} on {args.symbols} [{args.start} -> {args.end}] "
        f"source={args.source} variant={variant}\n"
        f"  entries labeled:   {len(rows)}\n"
        f"  censored dropped:  {censored}\n"
        f"  rows written:      {written}  -> {args.out}\n"
        f"  label balance:     y=1 {wins} / y=0 {losses} ({_win_pct(wins, len(complete))})\n"
        f"  DSR-power floor:   {_floor_line(floor)}\n"
        f"  sufficiency:       {_sufficiency_verdict(floor, written)}"
    )


def _sufficiency_floor(interval: str, complete: list[LabeledRow]) -> SufficiencyFloor:
    """The cadence-sized DSR-power floor from the run's own net-R / holding (ADR-007 §3)."""
    net_r = [r.net_r for r in complete]
    mean_bars = fmean(r.bars_held for r in complete) if complete else None
    return min_sufficient_trades(interval, net_r=net_r or None, mean_bars_held=mean_bars)


def _floor_line(floor: SufficiencyFloor) -> str:
    target = "n/a (under-powered at this cadence)" if floor.min_trades is None else str(floor.min_trades)
    return (
        f"{target} trades  "
        f"[cadence={floor.bar_interval}, trades/yr~{floor.trades_per_year:.0f}, "
        f"SR*/trade={floor.per_trade_sharpe_target:.4f}, CPCV paths={floor.cpcv_num_paths}]"
    )


def _sufficiency_verdict(floor: SufficiencyFloor, written: int) -> str:
    if floor.min_trades is None:
        return "UNDER-POWERED (per-trade target does not clear the deflated benchmark)"
    if written >= floor.min_trades:
        return "YES"
    return f"NO (short by {floor.min_trades - written})"


def _win_pct(wins: int, total: int) -> str:
    return f"{100.0 * wins / total:.1f}% net-positive" if total else "n/a"


if __name__ == "__main__":
    raise SystemExit(main())
