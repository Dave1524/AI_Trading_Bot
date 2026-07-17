"""CLI: §5 promotion-gate report for a completed harness run (RESEARCH-001 DEV-C).

Research-only (§9). Lives under ``src/research/`` — NOT ``scripts/`` — because the
isolation test forbids ``scripts/`` from importing ``research``. Consumes a completed
run's output AS DATA: the ``hl_trade_journal`` net-R series selected by ``--variant``
(``net_realized_R`` is net-of-fee by construction) plus the §7 experiment-registry ledger
that supplies the honest DSR deflation inputs::

    PYTHONPATH=src python -m research.evaluate_promotion_gate \\
        --db data/research/backtest.db --variant bt_hl_ewmac \\
        --run-id <printed-by-run_backtest> \\
        --registry data/research/experiments.jsonl --bar-interval 1d \\
        [--mean-bars-held H] [--out data/research/gate_report.json]

Exit code 0 = report produced (a failing gate is the honest fail-closed state, not an
error); 1 = usage/data error (missing db). The db is opened read-only — the canonical
``data/hl_trading.db`` is never mutated.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from research import experiment_registry
from research.promotion_gate import (
    DEFAULT_MC_PATHS,
    DEFAULT_MC_SEED,
    DEFAULT_RISK_PER_TRADE_PCT,
    PromotionGateReport,
    evaluate_gate,
)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not Path(args.db).exists():
        print(f"ERROR: db not found: {args.db}")
        return 1
    ledger_rows = experiment_registry.read(args.registry)
    report = evaluate_gate(
        _net_r_series(args.db, args.variant, run_id=args.run_id),
        n_trials=experiment_registry.n_trials(ledger_rows),
        trial_sharpes=experiment_registry.trial_sharpes(ledger_rows),
        bar_interval=args.bar_interval,
        mean_bars_held=args.mean_bars_held,
        risk_per_trade_pct=args.risk_per_trade,
        mc_paths=args.mc_paths,
        mc_seed=args.seed,
        variant=args.variant,
        run_id=args.run_id,
    )
    if args.out:
        _write_report(args.out, report)
    print(report.render())
    return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="RESEARCH-001 §5 promotion gate: DSR · PF · MC trade-shuffle ruin."
    )
    parser.add_argument("--db", required=True, help="SQLite db holding hl_trade_journal")
    parser.add_argument("--variant", required=True, help="journal variant tag (e.g. bt_hl_ewmac)")
    parser.add_argument("--run-id", required=True, help="immutable backtest run identifier")
    parser.add_argument("--registry", required=True, help="§7 experiment-registry JSONL ledger")
    parser.add_argument("--bar-interval", required=True, help="strategy bar cadence (e.g. 1d)")
    parser.add_argument("--mean-bars-held", type=float, default=None,
                        help="realized mean holding in bars (annualization honesty)")
    parser.add_argument("--risk-per-trade", type=float, default=DEFAULT_RISK_PER_TRADE_PCT,
                        help="equity fraction risked per trade for the ruin equity model")
    parser.add_argument("--mc-paths", type=int, default=DEFAULT_MC_PATHS)
    parser.add_argument("--seed", type=int, default=DEFAULT_MC_SEED)
    parser.add_argument("--out", default=None, help="optional JSON report path under data/research/")
    return parser.parse_args(argv)


def _net_r_series(db_path: str, variant: str, *, run_id: str) -> list[float]:
    """One immutable run's net-R series, oldest exit first (read-only connection)."""
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT net_realized_R FROM hl_trade_journal "
            "WHERE variant = ? AND run_id = ? AND net_realized_R IS NOT NULL "
            "ORDER BY exit_ts_ms ASC",
            (variant, run_id),
        ).fetchall()
    return [float(value) for (value,) in rows if value is not None]


def _write_report(out: str, report: PromotionGateReport) -> None:
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
