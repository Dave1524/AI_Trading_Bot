"""CLI: §5 promotion-gate report for a completed harness run (RESEARCH-001 DEV-C).

Research-only (§9). Lives under ``src/research/`` — NOT ``scripts/`` — because the
isolation test forbids ``scripts/`` from importing ``research``. Consumes a completed
run's output AS DATA via the shared ``backtest.run_metrics`` service (HL PR-25 slice
2 / P3) — ONE completed run's net-R series (``net_realized_R``, net-of-fee by
construction, refusal-first: NULL rows, count drift, and unknown/dirty provenance all
raise rather than silently shrinking the series, killing the old ad hoc
``net_realized_R IS NOT NULL`` filter) plus the §7 experiment-registry ledger that
supplies the honest DSR deflation inputs::

    PYTHONPATH=src python -m research.evaluate_promotion_gate \\
        --db data/research/backtest.db --variant bt_hl_ewmac \\
        --run-id <printed-by-run_backtest> \\
        --registry data/research/experiments.jsonl \\
        [--bar-interval 1d] [--out data/research/gate_report.json]

The bar interval and the realized holding period are DERIVED from the run (HL
PR-28): the former off the manifest's ``config_json``, the latter from the
journal's own entry/exit timestamps against the stream's measured spacing.
``--bar-interval`` survives only as an optional assertion that REFUSES on
mismatch; ``--mean-bars-held`` is gone. Both used to be operator-typed and
checked against nothing, and both feed DSR's annualization in the
promotion-easier direction when understated.

Exit code 0 = report produced (a failing gate is the honest fail-closed state, not an
error); 1 = usage/data error (missing db, or the run is not an eligible promotion
candidate — unknown/running/failed run_id, variant mismatch, NULL net columns,
count drift, or an unknown/dirty ``code_revision``: the gate refuses to promote off
an unidentifiable build, B-DIRTY). The db is opened read-only (``DatabaseManager``
``read_only=True``, B6) — the canonical ``data/hl_trading.db`` is never mutated.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from backtest import run_metrics
from backtest.run_manifest import BacktestRunError
from research import experiment_registry
from research.promotion_gate import (
    DEFAULT_MC_PATHS,
    DEFAULT_MC_SEED,
    DEFAULT_RISK_PER_TRADE_PCT,
    PromotionGateReport,
    evaluate_gate,
)
from storage.database import DatabaseManager


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not Path(args.db).exists():
        print(f"ERROR: db not found: {args.db}")
        return 1
    ledger_rows = experiment_registry.read(args.registry)
    db = DatabaseManager(args.db, read_only=True)
    try:
        metrics = run_metrics.load_completed_run_metrics(
            db, args.run_id, variant=args.variant
        )
        # evaluate_gate is INSIDE the try on purpose: it re-refuses an unknown/dirty
        # build (PromotionGateError, a BacktestRunError). The reader above already
        # refuses one by default, so this arm is unreachable via this CLI today —
        # it exists so the ineligibility stays an exit-1 refusal rather than a
        # traceback if that default is ever relaxed here.
        report = evaluate_gate(
            metrics,
            n_trials=experiment_registry.n_trials(ledger_rows),
            trial_sharpes=experiment_registry.trial_sharpes(ledger_rows),
            bar_interval=args.bar_interval,
            risk_per_trade_pct=args.risk_per_trade,
            mc_paths=args.mc_paths,
            mc_seed=args.seed,
        )
    except BacktestRunError as exc:
        print(f"ERROR: {exc}")
        return 1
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
    parser.add_argument(
        "--bar-interval", default=None,
        help="OPTIONAL cross-check of the run's declared cadence; the value is read "
             "off the manifest either way, and a mismatch REFUSES (HL PR-28). There "
             "is deliberately no --mean-bars-held: it is derived from the journal, "
             "because an invented holding period moved the measured DSR hurdle from "
             "0.426 to 1.544",
    )
    parser.add_argument("--risk-per-trade", type=float, default=DEFAULT_RISK_PER_TRADE_PCT,
                        help="equity fraction risked per trade for the ruin equity model")
    parser.add_argument("--mc-paths", type=int, default=DEFAULT_MC_PATHS)
    parser.add_argument("--seed", type=int, default=DEFAULT_MC_SEED)
    parser.add_argument("--out", default=None, help="optional JSON report path under data/research/")
    return parser.parse_args(argv)


def _write_report(out: str, report: PromotionGateReport) -> None:
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
