"""Seed the §7 experiment registry from the A1 real-perp backtest journal (RESEARCH-001).

Research-only (§9): never imported by the live bot/engine. A one-time-per-journal backfill
that makes the honest DSR ``N`` explicit before the first §5 promotion-gate read. The A1
session (DOC-004 "[2026-07-08] — Track-A A1") ran 3 strategies × 2 symbols × 2 sources = 12
configs with gates OFF; §7 population discipline requires each logged, or its trial silently
does not count toward ``N`` and every downstream DSR verdict is optimistically biased.

For each config this reads its net-of-fee per-trade R series from ``hl_trade_journal``
(read-only) and logs its **full-sample per-trade Sharpe** (``deflated_sharpe.sharpe_ratio``)
as the single ``oos_fold_sharpes`` entry — an honest CAVEAT, not a true CPCV OOS fold: the A1
runs had no IS/OOS split, so this under-states cross-trial variance and the resulting DSR read
is directional/first-pass, not a deflated verdict. Configs with <2 trades (both ``ewmac``
runs produced 0) carry ``oos_fold_sharpes=[]`` / ``in_sample_sharpe=None`` — they count toward
``N`` (multiple-testing burden) without contributing a trial Sharpe.

    PYTHONPATH=src python -m research.a1_registry_seed \\
        --db data/research/backtest_a1.db --registry data/research/experiments.jsonl
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from research.deflated_sharpe import sharpe_ratio
from research.experiment_registry import ExperimentRow, append

__all__ = [
    "A1_SOURCES",
    "A1_STRATEGIES",
    "A1_SYMBOLS",
    "A1_WINDOW",
    "a1_configs",
    "a1_params",
    "a1_variant",
    "main",
    "net_r_for_variant",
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


def net_r_for_variant(db_path: str, variant: str) -> list[float]:
    """One config's net-R series, oldest exit first (read-only; canonical DB untouched).

    A registry row represents one experiment, not a blend of reruns. The historical
    A1 convention is one run per variant; if a variant has been replayed, callers
    must select a concrete run before seeding rather than silently aggregating it.
    """
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
        rows = conn.execute(
            "SELECT net_realized_R, run_id FROM hl_trade_journal "
            "WHERE variant = ? AND net_realized_R IS NOT NULL ORDER BY exit_ts_ms ASC",
            (variant,),
        ).fetchall()
    run_ids = {run_id for _, run_id in rows}
    if len(run_ids) > 1:
        raise ValueError(f"variant {variant!r} has multiple run_ids; seed one run explicitly")
    if run_ids == {None}:
        raise ValueError(f"variant {variant!r} has net R without a run_id")
    return [float(value) for value, _ in rows if value is not None]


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
    rows: list[ExperimentRow] = []
    for variant, params in a1_configs():
        net_r = net_r_for_variant(db_path, variant)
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
    """CLI entry: seed the registry from the A1 journal. 0 = seeded, 1 = db not found."""
    args = _parse_args(argv)
    if not Path(args.db).exists():
        print(f"ERROR: db not found: {args.db}")
        return 1
    rows = seed(args.db, args.registry)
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
