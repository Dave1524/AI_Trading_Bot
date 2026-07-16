#!/usr/bin/env python
"""Target-geometry screen: 3R-minimum vs reachable-next-level (RESEARCH-001 §5 / Track-B).

Drives the existing PipelineBacktester twice per cell (Rule A = reachable, Rule B = runner_3r)
over the run matrix:

  strategies × timeframes × cost scenarios × symbols

Writes a paired triage table (KEEP-3R / NO-DIFF / WORSE) to data/research/target_geometry/
and prints a readable summary with the honesty banner.

BINDING RULING (RESEARCH-001 §5): Yahoo data is a THESIS SCREEN ONLY — zero promotion weight.
Promotion requires Tier 2 (CPCV + L2 archive + VPIN). See RESEARCH-001 §5.

Research isolation:
  - writes to data/research/target_geometry/ only (NEVER data/hl_trading.db)
  - all trades variant=bt_tgt_*
  - imports nothing from agents / executor / scripts/run_hl
"""

from __future__ import annotations

import csv
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Self-inserts src/ on path so the module can be run directly without make.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from backtest.pipeline_backtester import PipelineBacktester, default_backtest_config
from backtest.reports import compute_metrics
from backtest.yahoo_source import YahooDataSource
from storage.database import DatabaseManager
from storage import hl_fills_repo

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

HONESTY_BANNER = (
    "THESIS SCREEN — Yahoo gates-OFF — ZERO promotion weight. "
    "Promotion requires Tier 2 (CPCV + L2 archive + VPIN). See RESEARCH-001 §5."
)

# Rule A = control (no overlay, calculator defaults kick in).
# Rule B = 3R-minimum (nearest structural level whose net R ≥ 3.0; arithmetic fallback = 3R).
TARGET_PRESETS: dict[str, dict[str, Any]] = {
    "reachable": {},
    "runner_3r": {"min_net_r": 3.0, "min_r": 3.0, "min_r_range": 3.0},
}

# cost: (taker_fee_bps/leg, slippage_bps/leg)
COST_SCENARIOS: dict[str, tuple[float, float]] = {
    "12bps": (2.5, 3.5),
    "16bps": (4.5, 3.5),
}

STRATEGIES = ["hl_range_reversion", "hl_v_reversal"]
TIMEFRAMES = ["1d", "4h"]
SYMBOLS = ["BTC-USD", "ETH-USD"]

# yfinance rejects intraday requests starting >730 days before *request time*,
# so intraday starts must stay inside that rolling ceiling; daily goes back years.
# 1h is not part of the briefed default matrix (TIMEFRAMES) — it is the
# frequency-extension cell set, run explicitly via --timeframes 1h.
YAHOO_WINDOWS = {
    "1d": ("2018-01-01", "2026-06-28"),
    "4h": ("2024-08-01", "2026-06-28"),  # inside the rolling 730-day ceiling
    "1h": ("2024-08-01", "2026-06-28"),  # inside the rolling 730-day ceiling
}

CAPITAL_USD = 10_000.0
RESEARCH_DB = "data/research/target_geometry/journal.db"
RESEARCH_DIR = "data/research/target_geometry"
_VARIANT_PREFIX = "bt_tgt"
_UNDERPOWERED_N = 3_000  # quant minimum sample — flag below this
_PAIRED_MARGIN = 50.0    # USD; Δ < margin → NO-DIFF

# Target-hit exit reasons (from bar_exit_resolver.py)
_TARGET_HIT_REASONS = frozenset(["target_hit"])


# ---------------------------------------------------------------------------
# Pure helpers (testable, no side-effects)
# ---------------------------------------------------------------------------


def apply_target_preset(name: str, base_config: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of base_config with the named preset's keys overlaid.

    ``reachable`` returns an equal-but-not-same copy (no preset keys added).
    ``runner_3r`` overlays min_net_r / min_r / min_r_range = 3.0.
    Never mutates the input.
    Raises KeyError for unknown preset names.
    """
    if name not in TARGET_PRESETS:
        raise KeyError(f"Unknown target preset {name!r}; valid: {list(TARGET_PRESETS)}")
    result = dict(base_config)
    result.update(TARGET_PRESETS[name])
    return result


def target_hit_rate(closed_trades: list[dict[str, Any]]) -> float:
    """Fraction of closed trades in which a take-profit target filled.

    Counts a trade when its final exit reason is ``target_hit`` (single-target
    path) OR when ``n_exits > 1`` — under ratchet management TP fills are
    partial exits (journal ``n_exits`` = tranches_filled + 1), so the final
    reason is the ratcheted stop, never ``target_hit``.
    Returns 0.0 on an empty list (no divide-by-zero).
    """
    if not closed_trades:
        return 0.0
    hits = sum(
        1
        for t in closed_trades
        if t.get("exit_reason") in _TARGET_HIT_REASONS or int(t.get("n_exits") or 1) > 1
    )
    return hits / len(closed_trades)


def build_triage_row(
    *,
    strategy: str,
    timeframe: str,
    cost_scenario: str,
    preset: str,
    net_pnl: float,
    profit_factor: float,
    n: int,
    win_rate: float,
    target_hit_rate: float,  # noqa: F811 — parameter shadows module fn, intentional
    avg_r: float,
    max_dd: float,
    regime_mix: dict[str, float],
    symbol: str,
) -> dict[str, Any]:
    """Assemble one triage-table row dict; sets UNDERPOWERED when N < 3000."""
    return {
        "strategy": strategy,
        "timeframe": timeframe,
        "cost_scenario": cost_scenario,
        "preset": preset,
        "symbol": symbol,
        "net_pnl": net_pnl,
        "profit_factor": profit_factor,
        "n": n,
        "win_rate": win_rate,
        "target_hit_rate": target_hit_rate,
        "avg_r": avg_r,
        "max_dd": max_dd,
        "regime_mix": regime_mix,
        "underpowered": n < _UNDERPOWERED_N,
    }


def paired_verdict(
    row_a: dict[str, Any],
    row_b: dict[str, Any],
    margin: float = _PAIRED_MARGIN,
) -> str:
    """Compare B (runner_3r) against A (reachable) by net P&L.

    Returns:
        ``NO-DATA``  — both cells have zero trades (e.g. the data source
                       failed); absence of evidence must not read as NO-DIFF
        ``KEEP-3R``  — B net P&L beats A by > margin
        ``NO-DIFF``  — |Δ| ≤ margin
        ``WORSE``    — B net P&L < A by > margin
    """
    if int(row_a.get("n", 1) or 0) == 0 and int(row_b.get("n", 1) or 0) == 0:
        return "NO-DATA"
    delta = float(row_b["net_pnl"]) - float(row_a["net_pnl"])
    if delta > margin:
        return "KEEP-3R"
    if delta < -margin:
        return "WORSE"
    return "NO-DIFF"


# ---------------------------------------------------------------------------
# Run logic
# ---------------------------------------------------------------------------


def _build_config(
    interval: str,
    cost_scenario: str,
    preset: str,
) -> dict[str, Any]:
    """Build a config dict: default preset → cost overlay → target preset overlay."""
    config = default_backtest_config(bar_interval=interval)
    fee_bps, slip_bps = COST_SCENARIOS[cost_scenario]
    config["taker_fee_bps"] = fee_bps
    config["slippage_bps"] = slip_bps
    config = apply_target_preset(preset, config)
    return config


def _harvest_regime_mix(journal_rows: list[dict[str, Any]]) -> dict[str, float]:
    """Compute % of trades per regime label from journal rows."""
    if not journal_rows:
        return {}
    total = len(journal_rows)
    counts: dict[str, int] = {}
    for row in journal_rows:
        regime = str(row.get("regime", "unknown"))
        counts[regime] = counts.get(regime, 0) + 1
    return {r: round(c / total, 3) for r, c in sorted(counts.items())}


def _run_one_cell(
    *,
    strategy: str,
    timeframe: str,
    cost_scenario: str,
    preset: str,
    symbol: str,
    db: DatabaseManager,
    variant_tag: str,
) -> dict[str, Any]:
    """Run one (strategy × timeframe × cost × preset × symbol) cell and return a triage row."""
    start, end = YAHOO_WINDOWS[timeframe]
    config = _build_config(timeframe, cost_scenario, preset)
    backtester = PipelineBacktester(
        config=config,
        capital_usd=CAPITAL_USD,
        variant=variant_tag,
    )
    source = YahooDataSource(symbol=symbol, start=start, end=end, interval=timeframe)
    result = backtester.run(strategy, source, db=db)

    metrics = compute_metrics(result)

    # Derive per-trade data for target-hit rate and regime mix from the journal.
    # We use the trade_ledger rows (PipelineBacktester writes them in _record_row).
    # Exit reasons live in the journal; we build a synthetic closed-trade list from
    # the ledger's realized_pnl rows paired with the backtester's internal tracking.
    # Since we want exit_reason for target_hit_rate, we read them from the DB journal.
    ledger = result.trade_ledger
    closed_ledger = ledger[ledger["realized_pnl_usd"] != 0.0]
    n_trades = len(closed_ledger)

    # Read exit reasons from the research DB (journal rows tagged with variant_tag).
    journal_rows = _read_journal_rows(db, variant_tag, strategy, symbol)
    thr = target_hit_rate(journal_rows)
    regime_mix = _harvest_regime_mix(journal_rows)

    net_pnl = float(result.equity_curve.iloc[-1]) - CAPITAL_USD if len(result.equity_curve) else 0.0
    avg_r = backtester.total_r / n_trades if n_trades > 0 else 0.0

    # Profit factor from wins/losses
    if not closed_ledger.empty:
        pnl = closed_ledger["realized_pnl_usd"].astype(float)
        wins_sum = float(pnl[pnl > 0].sum())
        loss_sum = abs(float(pnl[pnl < 0].sum()))
        profit_factor = wins_sum / loss_sum if loss_sum > 0 else (float("inf") if wins_sum > 0 else 0.0)
    else:
        profit_factor = 0.0

    return build_triage_row(
        strategy=strategy,
        timeframe=timeframe,
        cost_scenario=cost_scenario,
        preset=preset,
        symbol=symbol,
        net_pnl=net_pnl,
        profit_factor=profit_factor,
        n=n_trades,
        win_rate=metrics.win_rate,
        target_hit_rate=thr,
        avg_r=avg_r,
        max_dd=metrics.max_dd,
        regime_mix=regime_mix,
    )


def _read_journal_rows(
    db: DatabaseManager, variant: str, strategy: str, symbol: str
) -> list[dict[str, Any]]:
    """Read closed trade rows from hl_trade_journal for this cell."""
    try:
        cursor = db.execute(
            "SELECT exit_reason, regime, n_exits FROM hl_trade_journal "
            "WHERE variant = ? AND setup_id = ? AND symbol LIKE ?",
            (variant, strategy, f"{symbol.split('-')[0]}%"),
        )
        return [
            {"exit_reason": row[0], "regime": row[1], "n_exits": row[2]}
            for row in cursor.fetchall()
        ]
    except sqlite3.Error:
        # Journal table not initialized yet — cell reports empty diagnostics, run continues.
        return []


# ---------------------------------------------------------------------------
# Output / reporting
# ---------------------------------------------------------------------------


def _window_note(timeframe: str) -> str:
    """Render the Yahoo window line for one timeframe; intraday flags the ceiling."""
    start, end = YAHOO_WINDOWS[timeframe]
    if timeframe == "1d":
        return f"{start} → {end} (multi-year, BTC/ETH)"
    return f"{start} → {end} (rolling 730-day yfinance ceiling, bull-flattered window)"


def _format_regime_mix(regime_mix: dict[str, float]) -> str:
    if not regime_mix:
        return "n/a"
    return " | ".join(f"{k}:{v:.0%}" for k, v in regime_mix.items())


def _print_summary(
    rows: list[dict[str, Any]],
    delta_rows: list[dict[str, Any]],
    window_notes: dict[str, str],
) -> None:
    print("\n" + "=" * 80)
    print(f"TARGET GEOMETRY SCREEN — {HONESTY_BANNER}")
    print("=" * 80)

    # Window notes
    print("\nYahoo data windows used:")
    for tf, note in window_notes.items():
        print(f"  {tf}: {note}")

    print(
        "\nNote: N < 3000 = UNDERPOWERED (expected for HTF/Yahoo cells — screen only).\n"
        "      Intraday windows are bull-flattered (rolling 730-day yfinance ceiling —\n"
        "      per-timeframe windows listed above).\n"
        "      TRENDING cells: fixed-target geometry matters less; k_trail is the lever.\n"
        "      THR = TP-fill rate: final reason target_hit OR n_exits > 1 (ratchet\n"
        "      management fills TPs as partials, so the final reason is the stop).\n"
    )

    # Full matrix
    print(f"\n{'Strategy':<22} {'TF':<5} {'Cost':<8} {'Preset':<12} {'Symbol':<10} "
          f"{'N':>5} {'NetPnL':>10} {'PF':>6} {'WR':>6} {'THR':>6} {'AvgR':>6} {'MaxDD':>7} "
          f"{'Power':<13} {'Regime mix'}")
    print("-" * 140)
    for r in rows:
        power = "UNDERPOWERED" if r["underpowered"] else "ok"
        print(
            f"{r['strategy']:<22} {r['timeframe']:<5} {r['cost_scenario']:<8} "
            f"{r['preset']:<12} {r['symbol']:<10} "
            f"{r['n']:>5} {r['net_pnl']:>10.2f} {r['profit_factor']:>6.2f} "
            f"{r['win_rate']:>6.1%} {r['target_hit_rate']:>6.1%} {r['avg_r']:>6.3f} "
            f"{r['max_dd']:>7.2%} {power:<13} {_format_regime_mix(r['regime_mix'])}"
        )

    # Paired delta table
    print(f"\n\n{'=== PAIRED Δ(runner_3r − reachable) ==='}")
    print(f"\n{'Strategy':<22} {'TF':<5} {'Cost':<8} {'Symbol':<10} "
          f"{'Δ Net P&L':>12} {'Δ WR':>8} {'Δ THR':>8} {'Δ AvgR':>8} {'Verdict':<10}")
    print("-" * 100)
    for d in delta_rows:
        print(
            f"{d['strategy']:<22} {d['timeframe']:<5} {d['cost_scenario']:<8} "
            f"{d['symbol']:<10} "
            f"{d['delta_net_pnl']:>+12.2f} {d['delta_win_rate']:>+8.3f} "
            f"{d['delta_target_hit_rate']:>+8.3f} {d['delta_avg_r']:>+8.3f} "
            f"{d['verdict']:<10}"
        )

    # Count verdicts
    verdicts = [d["verdict"] for d in delta_rows]
    keep = verdicts.count("KEEP-3R")
    nodiff = verdicts.count("NO-DIFF")
    worse = verdicts.count("WORSE")
    print(f"\nSUMMARY: KEEP-3R={keep}  NO-DIFF={nodiff}  WORSE={worse} "
          f"(across {len(delta_rows)} strategy×TF×cost×symbol cells)")
    print(f"\n{HONESTY_BANNER}")
    print("=" * 80 + "\n")


def _write_csv(
    rows: list[dict[str, Any]],
    delta_rows: list[dict[str, Any]],
    out_dir: str,
    timestamp: str,
) -> None:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    matrix_path = Path(out_dir) / f"matrix_{timestamp}.csv"
    delta_path = Path(out_dir) / f"delta_{timestamp}.csv"

    if rows:
        matrix_fields = [
            "strategy", "timeframe", "cost_scenario", "preset", "symbol",
            "n", "net_pnl", "profit_factor", "win_rate", "target_hit_rate",
            "avg_r", "max_dd", "underpowered", "regime_mix",
        ]
        with matrix_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=matrix_fields, extrasaction="ignore")
            writer.writeheader()
            for r in rows:
                writer.writerow({**r, "regime_mix": _format_regime_mix(r["regime_mix"])})
        print(f"Matrix CSV: {matrix_path}")

    if delta_rows:
        delta_fields = [
            "strategy", "timeframe", "cost_scenario", "symbol",
            "delta_net_pnl", "delta_win_rate", "delta_target_hit_rate", "delta_avg_r", "verdict",
        ]
        with delta_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=delta_fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(delta_rows)
        print(f"Delta CSV:  {delta_path}")


# ---------------------------------------------------------------------------
# Main sweep loop
# ---------------------------------------------------------------------------


def run_screen(
    strategies: list[str] | None = None,
    timeframes: list[str] | None = None,
    cost_scenarios: list[str] | None = None,
    symbols: list[str] | None = None,
    *,
    db_path: str = RESEARCH_DB,
    out_dir: str = RESEARCH_DIR,
    timestamp: str | None = None,
    capital_usd: float = CAPITAL_USD,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Execute the full matrix and return (matrix_rows, delta_rows).

    Accepts parameter overrides for testing / focused reruns.
    """
    strategies = strategies or STRATEGIES
    timeframes = timeframes or TIMEFRAMES
    cost_scenarios = cost_scenarios or list(COST_SCENARIOS.keys())
    symbols = symbols or SYMBOLS
    ts = timestamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    Path(out_dir).mkdir(parents=True, exist_ok=True)
    db = DatabaseManager(db_path)
    hl_fills_repo.initialize_journal(db)

    all_rows: list[dict[str, Any]] = []

    print(HONESTY_BANNER)
    print(f"\nRunning {len(strategies)} strategies × {len(timeframes)} timeframes × "
          f"{len(cost_scenarios)} cost scenarios × 2 presets × {len(symbols)} symbols "
          f"= {len(strategies)*len(timeframes)*len(cost_scenarios)*2*len(symbols)} cells\n")

    for strategy in strategies:
        for timeframe in timeframes:
            for cost_scenario in cost_scenarios:
                for preset in TARGET_PRESETS:
                    for symbol in symbols:
                        variant_tag = f"{_VARIANT_PREFIX}_{preset[:4]}_{timeframe}_{cost_scenario}"
                        print(
                            f"  Running {strategy} / {timeframe} / {cost_scenario} / "
                            f"{preset} / {symbol} …",
                            end=" ",
                            flush=True,
                        )
                        try:
                            row = _run_one_cell(
                                strategy=strategy,
                                timeframe=timeframe,
                                cost_scenario=cost_scenario,
                                preset=preset,
                                symbol=symbol,
                                db=db,
                                variant_tag=variant_tag,
                            )
                            all_rows.append(row)
                            print(f"N={row['n']} net={row['net_pnl']:+.1f}")
                        except Exception as exc:
                            print(f"ERROR: {exc}")
                            # Record a zero-row so the matrix stays complete.
                            all_rows.append(
                                build_triage_row(
                                    strategy=strategy, timeframe=timeframe,
                                    cost_scenario=cost_scenario, preset=preset,
                                    symbol=symbol, net_pnl=float("nan"),
                                    profit_factor=0.0, n=0, win_rate=0.0,
                                    target_hit_rate=0.0, avg_r=0.0, max_dd=0.0,
                                    regime_mix={},
                                )
                            )

    # Build paired delta rows
    delta_rows: list[dict[str, Any]] = []
    for strategy in strategies:
        for timeframe in timeframes:
            for cost_scenario in cost_scenarios:
                for symbol in symbols:
                    row_a = next(
                        (r for r in all_rows
                         if r["strategy"] == strategy and r["timeframe"] == timeframe
                         and r["cost_scenario"] == cost_scenario and r["preset"] == "reachable"
                         and r["symbol"] == symbol),
                        None,
                    )
                    row_b = next(
                        (r for r in all_rows
                         if r["strategy"] == strategy and r["timeframe"] == timeframe
                         and r["cost_scenario"] == cost_scenario and r["preset"] == "runner_3r"
                         and r["symbol"] == symbol),
                        None,
                    )
                    if row_a is None or row_b is None:
                        continue
                    verdict = paired_verdict(row_a, row_b)
                    delta_rows.append({
                        "strategy": strategy,
                        "timeframe": timeframe,
                        "cost_scenario": cost_scenario,
                        "symbol": symbol,
                        "delta_net_pnl": row_b["net_pnl"] - row_a["net_pnl"],
                        "delta_win_rate": row_b["win_rate"] - row_a["win_rate"],
                        "delta_target_hit_rate": row_b["target_hit_rate"] - row_a["target_hit_rate"],
                        "delta_avg_r": row_b["avg_r"] - row_a["avg_r"],
                        "verdict": verdict,
                    })

    window_notes = {tf: _window_note(tf) for tf in timeframes if tf in YAHOO_WINDOWS}

    _print_summary(all_rows, delta_rows, window_notes)
    _write_csv(all_rows, delta_rows, out_dir, ts)

    return all_rows, delta_rows


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Target-geometry screen: 3R-min vs reachable (RESEARCH-001 §5)."
    )
    parser.add_argument("--strategies", nargs="+", default=None, help="strategy ids to test")
    parser.add_argument("--timeframes", nargs="+", default=None, help="e.g. 1d 4h")
    parser.add_argument("--cost-scenarios", nargs="+", default=None, help="e.g. 12bps 16bps")
    parser.add_argument("--symbols", nargs="+", default=None, help="e.g. BTC-USD ETH-USD")
    parser.add_argument("--db", default=RESEARCH_DB, help="research SQLite DB path")
    parser.add_argument("--out-dir", default=RESEARCH_DIR, help="CSV output directory")
    parser.add_argument("--capital", type=float, default=CAPITAL_USD, help="starting capital USD")
    args = parser.parse_args()

    run_screen(
        strategies=args.strategies,
        timeframes=args.timeframes,
        cost_scenarios=args.cost_scenarios,
        symbols=args.symbols,
        db_path=args.db,
        out_dir=args.out_dir,
        capital_usd=args.capital,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
