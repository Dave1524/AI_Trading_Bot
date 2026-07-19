"""Seed the §7 registry with the 4 pre-registered ``hl_range_reversion``@1h promotion configs.

Research-only (§9): never imported by the live bot/engine. Sibling of
:mod:`research.a1_registry_seed` for the DOC-004 [2026-07-16] K pre-registration —
BTC/ETH × 12/16 bps, ``--source hl --interval 1h``, requested window
2023-01-01 → 2026-07-16, gates OFF.

Same OOS-proxy caveat as A1: these runs have no IS/OOS split, so each config's
full-sample per-trade Sharpe (``deflated_sharpe.sharpe_ratio``) is logged as its
single ``oos_fold_sharpes`` entry, and the DSR read stays directional/first-pass.
Configs with <2 trades count toward ``N`` with an empty trial list — but the run
itself must be a GENUINELY COMPLETED backtest per config (0 trades in a completed
run is fine, B5; a config that was never run to completion is not — resolved via
``backtest.run_metrics.resolve_completed_run_id`` + ``load_completed_run_metrics``,
HL PR-25 slice 2 / P3, same as :func:`research.a1_registry_seed.net_r_for_completed_run`).

Data honesty: the HL candles API retains only ~5000 intraday bars, so the actual
1h serve is ≈ the most recent 205 days regardless of the requested window. The
params record the DECLARED config identity (idempotent hash); the actual serve is
recorded with the results in DOC-004.

    PYTHONPATH=src python -m research.promo_1h_registry_seed \\
        --db data/research/promo_1h/journal.db --registry data/research/experiments.jsonl
"""

from __future__ import annotations

import argparse
from pathlib import Path

from backtest.run_manifest import BacktestRunError
from research.a1_registry_seed import net_r_for_completed_run
from research.deflated_sharpe import sharpe_ratio
from research.experiment_registry import ExperimentRow, append
from storage.database import DatabaseManager

__all__ = [
    "PROMO_CONFIG_COUNT",
    "PROMO_COST_TAGS",
    "PROMO_SYMBOLS",
    "PROMO_WINDOW",
    "main",
    "promo_configs",
    "promo_params",
    "promo_variant",
    "seed",
]

PROMO_SYMBOLS = ("btc", "eth")
PROMO_COST_TAGS = ("12", "16")  # round-trip bps tag; 12 = gate basis, 16 = SME sensitivity
PROMO_CONFIG_COUNT = len(PROMO_SYMBOLS) * len(PROMO_COST_TAGS)

# Shared declared identity across the 4 configs (DOC-004 [2026-07-16] pre-registration).
PROMO_WINDOW = {
    "strategy": "range_reversion",
    "source": "hl",
    "bar_interval": "1h",
    "window_start": "2023-01-01",
    "window_end": "2026-07-16",
    "slippage_bps": 3.5,
    "gates": "off",
}


def promo_variant(symbol: str, cost_tag: str) -> str:
    """Journal variant tag for a config, e.g. ``bt_1h_promo_btc_12``."""
    return f"bt_1h_promo_{symbol}_{cost_tag}"


def promo_params(symbol: str, cost_tag: str) -> dict:
    """Declared config identity (hashed for the registry)."""
    return {**PROMO_WINDOW, "symbol": symbol, "cost_bps": float(cost_tag)}


def promo_configs() -> list[tuple[str, dict]]:
    """The 4 pre-registered ``(variant, params)`` configs, cost-major within symbol order."""
    return [
        (promo_variant(symbol, cost_tag), promo_params(symbol, cost_tag))
        for cost_tag in PROMO_COST_TAGS
        for symbol in PROMO_SYMBOLS
    ]


def seed(
    db_path: str,
    registry_path: str | Path,
    *,
    git_sha: str | None = None,
    git_dirty: bool | None = None,
    timestamp: str | None = None,
) -> list[ExperimentRow]:
    """Log the 4 promo configs to the §7 ledger; idempotent on each config hash."""
    db = DatabaseManager(db_path, read_only=True)
    rows: list[ExperimentRow] = []
    for variant, params in promo_configs():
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
    """CLI entry: seed the registry from the promo journal.

    0 = seeded, 1 = db not found OR any config is not an eligible completed run
    (never run, ambiguous >1 completed run, count drift, unknown/dirty
    ``code_revision`` — B3/B-DIRTY).
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", required=True, help="SQLite db holding hl_trade_journal")
    parser.add_argument("--registry", required=True, help="§7 experiment-registry JSONL ledger")
    args = parser.parse_args(argv)
    if not Path(args.db).exists():
        print(f"ERROR: db not found: {args.db}")
        return 1
    try:
        rows = seed(args.db, args.registry)
    except BacktestRunError as exc:
        print(f"ERROR: {exc}")
        return 1
    for row in rows:
        print(
            f"seeded {row.params['symbol']}/{row.params['cost_bps']:.0f}bps: "
            f"n_trades={row.n_trades} sharpe={row.in_sample_sharpe}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
