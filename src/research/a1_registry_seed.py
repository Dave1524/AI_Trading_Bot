"""Seed the §7 experiment registry from the A1 real-perp backtest journal (RESEARCH-001).

Research-only (§9): never imported by the live bot/engine. A one-time-per-journal backfill
that makes the honest DSR ``N`` explicit before the first §5 promotion-gate read. The A1
session (DOC-004 "[2026-07-08] — Track-A A1") ran 3 strategies × 2 symbols × 2 sources = 12
configs with gates OFF; §7 population discipline requires each logged, or its trial silently
does not count toward ``N`` and every downstream DSR verdict is optimistically biased.

For each config this resolves ITS ONE completed run (``backtest.run_metrics``,
HL PR-25 slice 2 / P3 — ``resolve_completed_run_id`` + ``load_completed_run_metrics``,
read-only, canonical DB untouched) and logs its **full-sample per-trade Sharpe**
(``deflated_sharpe.sharpe_ratio``) as the single ``oos_fold_sharpes`` entry — an honest
CAVEAT, not a true CPCV OOS fold: the A1 runs had no IS/OOS split, so this under-states
cross-trial variance and the resulting DSR read is directional/first-pass, not a deflated
verdict. Configs with <2 trades (both ``ewmac`` runs produced 0) carry
``oos_fold_sharpes=[]`` / ``in_sample_sharpe=None`` — they count toward ``N``
(multiple-testing burden) without contributing a trial Sharpe. This still requires a
GENUINELY COMPLETED run per config (0 trades is fine — B5; never having been run at all
is not) — closes the worse of the two holes the old ad hoc ``net_r_for_variant`` left
open: a crashed/partial run's rows could seed this append-only ledger, permanently
inflating every future DSR read's ``N``.

CAVEAT (flag, not silently reconciled): the actual historical
``data/research/backtest_a1.db`` (2026-07-08) PREDATES the ``backtest_runs`` manifest
table (P0/slice 1) — it is the canonical pre-P0 example in the PR-25 slice-2 brief's B7.
Re-running this seeder against that exact file now raises ``RunNotCompletedError`` for
every config ("no backtest_runs table — pre-P0 db, not eligible") rather than degrading
to an empty series. The one-time historical backfill already happened (this tool is
idempotent on the registry's config hash); a NEW backfill needs a post-P0 db that
actually carries completed manifests for all 12 configs.

    PYTHONPATH=src python -m research.a1_registry_seed \\
        --db data/research/backtest_a1.db --registry data/research/experiments.jsonl
"""

from __future__ import annotations

import argparse
from pathlib import Path

from backtest import run_metrics
from backtest.run_manifest import BacktestRunError
from research.deflated_sharpe import sharpe_ratio
from research.experiment_registry import ExperimentRow, append
from storage.database import DatabaseManager

__all__ = [
    "A1_SOURCES",
    "A1_STRATEGIES",
    "A1_SYMBOLS",
    "A1_WINDOW",
    "a1_configs",
    "a1_params",
    "a1_variant",
    "main",
    "net_r_for_completed_run",
    "seed",
]

# The A1 search space (DOC-004 "[2026-07-08] — Track-A A1"). Source token is the journal
# variant prefix: ``bt_hl_*`` (real HL perp OHLC) vs ``bt_yahoo_cmp_*`` (same-window spot control).
A1_STRATEGIES = ("range_reversion", "v_reversal", "ewmac")
A1_SYMBOLS = ("btc", "eth")
A1_SOURCES = ("hl", "yahoo_cmp")

# Shared run identity across all 12 configs — the controlled comparison window and cost basis.
A1_WINDOW = {
    "bar_interval": "1d",
    "window_start": "2023-01-01",
    "window_end": "2026-07-08",
    "cost_bps": 12.0,
    "slippage_bps": 3.5,
    "gates": "off",
}


def a1_variant(source: str, strategy: str, symbol: str) -> str:
    """Journal variant tag for a config, e.g. ``bt_hl_range_reversion_btc``."""
    return f"bt_{source}_{strategy}_{symbol}"


def a1_params(source: str, strategy: str, symbol: str) -> dict:
    """Config identity (hashed for the registry) — strategy/symbol/source over the shared window."""
    return {"strategy": strategy, "symbol": symbol, "source": source, **A1_WINDOW}


def a1_configs() -> list[tuple[str, dict]]:
    """All 12 A1 ``(variant, params)`` configs — the honest DSR ``N`` for the first §5 read."""
    return [
        (a1_variant(source, strategy, symbol), a1_params(source, strategy, symbol))
        for source in A1_SOURCES
        for strategy in A1_STRATEGIES
        for symbol in A1_SYMBOLS
    ]


def net_r_for_completed_run(db: DatabaseManager, variant: str) -> list[float]:
    """One config's net-R series, oldest exit first — resolved through the ONE
    completed run for ``variant`` (``run_metrics``, B3/B6). Raises
    ``backtest.run_manifest.RunNotCompletedError``/``run_metrics.RunMetricsError``
    (both ``BacktestRunError``) if the variant was never run to completion, has
    >1 completed run (seed one explicitly via a narrower db), or fails any other
    eligibility check (NULL net columns, count drift, unknown/dirty
    ``code_revision``) — an eligibility filter, not a fallback: a crashed/partial
    run's rows must never seed this append-only ledger.
    """
    run_id = run_metrics.resolve_completed_run_id(db, variant)
    metrics = run_metrics.load_completed_run_metrics(db, run_id, variant=variant)
    return list(metrics.net_r)


def seed(
    db_path: str,
    registry_path: str | Path,
    *,
    git_sha: str | None = None,
    git_dirty: bool | None = None,
    timestamp: str | None = None,
) -> list[ExperimentRow]:
    """Log all 12 A1 configs to the §7 ledger; idempotent on each canonical config hash.

    Returns one :class:`ExperimentRow` per config (existing row for an already-logged hash).
    ``git_sha``/``timestamp`` default to the resolved HEAD / now-UTC — pass them for deterministic
    replays. A config's full-sample per-trade Sharpe becomes its single ``oos_fold_sharpes`` entry
    (empty for <2-trade configs); see the module docstring for the OOS-proxy caveat.
    """
    db = DatabaseManager(db_path, read_only=True)
    rows: list[ExperimentRow] = []
    for variant, params in a1_configs():
        net_r = net_r_for_completed_run(db, variant)
        sr = sharpe_ratio(net_r)
        rows.append(
            append(
                registry_path,
                params,
                in_sample_sharpe=sr,
                oos_fold_sharpes=[] if sr is None else [sr],
                n_trades=len(net_r),
                git_sha=git_sha,
                git_dirty=git_dirty,
                timestamp=timestamp,
            )
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    """CLI entry: seed the registry from the A1 journal.

    0 = seeded, 1 = db not found OR any config is not an eligible completed run
    (never run, ambiguous >1 completed run, count drift, unknown/dirty
    ``code_revision`` — B3/B-DIRTY: nothing unidentifiable enters the ledger).
    """
    args = _parse_args(argv)
    if not Path(args.db).exists():
        print(f"ERROR: db not found: {args.db}")
        return 1
    try:
        rows = seed(args.db, args.registry)
    except BacktestRunError as exc:
        print(f"ERROR: {exc}")
        return 1
    logged = sum(1 for r in rows if r.oos_fold_sharpes)
    print(
        f"seeded {len(rows)} A1 configs → {args.registry} "
        f"({logged} with a trial Sharpe, {len(rows) - logged} zero-trade)"
    )
    return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="RESEARCH-001 §7: seed the experiment registry from the A1 journal."
    )
    parser.add_argument("--db", required=True, help="SQLite db holding hl_trade_journal (A1)")
    parser.add_argument("--registry", required=True, help="§7 experiment-registry JSONL ledger")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
