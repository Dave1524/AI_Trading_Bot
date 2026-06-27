"""CLI: generate the net-of-fee labeled dataset from the Track-A archive (RESEARCH-001 Spike).

Research-only (§9). Lives under ``src/research/`` — NOT ``scripts/`` — because the
isolation test forbids ``scripts/`` from importing ``research``. Run with src on the path:

    PYTHONPATH=src python -m research.generate_labels \\
        --strategy hl_trend_continuation --symbols BTC \\
        --start 2026-03-22 --end 2026-04-30 --data-dir data/raw \\
        --out data/research/labels_trackA_hl_trend_continuation.jsonl

Replays ``ArchiveDataSource`` → ``CleanCandleSource`` (S0 dedup) → ``LabelGenerator`` →
``write_jsonl``, then prints entries-found / rows-written / label balance and a
``>= 3000`` throughput check (the LOCKED spike minimum, spec §8/§12). The canonical
``data/hl_trading.db`` is never touched — the only output is the JSONL artifact.
"""

from __future__ import annotations

import argparse
from datetime import date

from backtest.archive_source import ArchiveDataSource
from backtest.pipeline_backtester import default_archive_config
from research.clean_candle_source import CleanCandleSource
from research.label_generator import LabelGenerator
from research.label_row import LabeledRow
from research.label_writer import write_jsonl

_LOCKED_MIN_TRADES = 3000
_DEFAULT_OUT = "data/research/labels_trackA.jsonl"


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    source = CleanCandleSource(
        ArchiveDataSource(
            data_dir=args.data_dir,
            symbols=[s.strip() for s in args.symbols.split(",") if s.strip()],
            start_date=date.fromisoformat(args.start),
            end_date=date.fromisoformat(args.end),
        )
    )
    config = default_archive_config(bar_interval=args.interval)
    generator = LabelGenerator(strategy_id=args.strategy, config=config, variant=args.variant)
    rows = generator.generate(source)
    written = write_jsonl(rows, args.out, drop_censored=True)
    print(_summary(args, rows, written))
    return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="RESEARCH-001 S2 net-of-fee label generation (Track A archive replay)."
    )
    parser.add_argument("--strategy", default="hl_trend_continuation", help="registered setup_id")
    parser.add_argument("--symbols", required=True, help="HL symbol(s), single recommended (BTC)")
    parser.add_argument("--start", required=True, help="ISO start date (e.g. 2026-03-22)")
    parser.add_argument("--end", required=True, help="ISO end date (e.g. 2026-04-30)")
    parser.add_argument("--interval", default="1m", help="archive bar interval (default 1m)")
    parser.add_argument("--data-dir", default="data/raw",
                        help="archive root: {data_dir}/{stream}/{symbol}/{date}.jsonl.gz")
    parser.add_argument("--variant", default="bt_trackA", help="artifact variant tag (bt_*)")
    parser.add_argument("--out", default=_DEFAULT_OUT, help="output JSONL path under data/research/")
    return parser.parse_args(argv)


def _summary(args: argparse.Namespace, rows: list[LabeledRow], written: int) -> str:
    complete = [r for r in rows if r.complete]
    censored = len(rows) - len(complete)
    wins = sum(1 for r in complete if r.y == 1)
    losses = len(complete) - wins
    enough = "YES" if written >= _LOCKED_MIN_TRADES else f"NO (short by {_LOCKED_MIN_TRADES - written})"
    return (
        f"Label generation {args.strategy} on {args.symbols} [{args.start} -> {args.end}] "
        f"variant={args.variant}\n"
        f"  entries labeled:   {len(rows)}\n"
        f"  censored dropped:  {censored}\n"
        f"  rows written:      {written}  -> {args.out}\n"
        f"  label balance:     y=1 {wins} / y=0 {losses} ({_win_pct(wins, len(complete))})\n"
        f"  >= {_LOCKED_MIN_TRADES} locked min: {enough}"
    )


def _win_pct(wins: int, total: int) -> str:
    return f"{100.0 * wins / total:.1f}% net-positive" if total else "n/a"


if __name__ == "__main__":
    raise SystemExit(main())
