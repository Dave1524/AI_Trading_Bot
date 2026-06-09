#!/usr/bin/env python3
"""Offline pre-live validation gate for the HL Exit Engine (SPEC-009 S11).

Runs Monte-Carlo risk-of-ruin, a walk-forward backtest of the exit rules, and a
per-archetype expectancy study, then applies the SPEC-009 S11.1/S11.2 pre-live
gate and writes a structured report. OFFLINE only — no live path, no agents, no
enforcement (that is Story 06).

Usage:
    python scripts/validate_exit_engine.py --symbols BTC ETH \\
        --start 2025-01-01 --end 2025-03-31 \\
        --risk-pct 0.01 --window-days 30 --step-days 7 --n-sims 10000 \\
        --out-dir reports/validation

Exit code: 0 if the gate APPROVES, 1 if it REJECTS or on any error.
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from config.loader import load_config
from storage.database import DatabaseManager
from storage.run_store import RunStore
from storage import journal_repo
from backtest.replay import ReplayRunner
from execution.paper_sim import PaperSim
from validation.archetype_study import ArchetypeStudy, ArchetypeTradeRecord
from validation.gate import PreLiveGate
from validation.monte_carlo import MonteCarloValidator
from validation.report import ReportWriter
from validation.walk_forward import WalkForwardConfig, WalkForwardRunner

log = logging.getLogger("validate_exit_engine")

# Placeholder edge when no measured data exists: SPEC-009 S7 trend archetype. The
# gate cannot certify on this — walk-forward folds will be absent.
_PLACEHOLDER_EDGE = (0.35, 3.0, 1.0)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # The replay logs one WARNING per missing archive file; the CLI summarizes
    # missing-data itself, so suppress the per-file spam.
    logging.getLogger("backtest.replay").setLevel(logging.ERROR)
    args = _parse_args(argv)
    try:
        return _run(args)
    except Exception as exc:  # failure-safe: any error -> gate fails (SPEC-009 S9)
        print(f"ERROR validate_exit_engine: {exc}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config).validation
    records = _load_journal_records(args.db_path)
    wf_results = _run_walk_forward(args, cfg)

    win_rate, avg_win_r, avg_loss_r, source = _resolve_edge(records, wf_results)
    log.info("Edge source: %s (win_rate=%.3f avg_win=%.2fR avg_loss=%.2fR)",
             source, win_rate, avg_win_r, avg_loss_r)

    mc_result = MonteCarloValidator(seed=cfg.mc_seed).simulate(
        win_rate=win_rate, avg_win_r=avg_win_r, avg_loss_r=avg_loss_r,
        risk_pct=args.risk_pct, n_trades=cfg.n_trades_mc, n_sims=args.n_sims,
    )
    archetype_report = ArchetypeStudy.run(records)
    gate = PreLiveGate(
        max_ruin_10pct=cfg.max_ruin_10pct,
        max_ruin_20pct=cfg.max_ruin_20pct,
        max_ruin_50pct=cfg.max_ruin_50pct,
        min_passing_windows_frac=cfg.min_passing_windows_frac,
        min_windows=cfg.min_windows,
    )
    decision = gate.evaluate(mc_result, wf_results, archetype_report)

    paths = _write_report(args, cfg, mc_result, wf_results, archetype_report, decision)
    _print_report(decision, mc_result, wf_results, archetype_report, source, paths)
    return 0 if decision.approved else 1


def _run_walk_forward(args: argparse.Namespace, cfg) -> list:
    wf_config = WalkForwardConfig(
        window_days=args.window_days,
        step_days=args.step_days,
        in_sample_frac=cfg.in_sample_frac,
        min_trades_for_gate=cfg.min_trades_for_gate,
        fee_bps=cfg.fee_bps_taker,
        entry_slip_bps=cfg.entry_slip_bps,
        stop_slip_bps=cfg.stop_slip_bps,
        target_slip_bps=cfg.target_slip_bps,
        risk_pct=args.risk_pct,
    )
    runner = WalkForwardRunner(ReplayRunner(args.data_dir), PaperSim(), wf_config)
    exit_config = {"k_atr": args.k_atr, "target_r": args.target_r}
    results = runner.run(args.symbols, (args.start, args.end), exit_config)
    if not results:
        log.warning("Walk-forward produced no folds (missing replay data in %s) — "
                    "gate cannot certify without out-of-sample folds", args.data_dir)
    return results


def _resolve_edge(records, wf_results) -> tuple[float, float, float, str]:
    """Measured edge for the Monte Carlo: journal first, then walk-forward, then placeholder."""
    journal_edge = _edge_from_r([r.r_multiple for r in records])
    if journal_edge is not None:
        return (*journal_edge, "journal")
    wf_edge = _pooled_edge_from_wf(wf_results)
    if wf_edge is not None:
        return (*wf_edge, "walk_forward_oos")
    return (*_PLACEHOLDER_EDGE, "placeholder (NOT certifiable)")


def _edge_from_r(r_values: list[float]) -> tuple[float, float, float] | None:
    if not r_values:
        return None
    wins = [r for r in r_values if r > 0]
    losses = [-r for r in r_values if r <= 0]
    win_rate = len(wins) / len(r_values)
    avg_win_r = sum(wins) / len(wins) if wins else 0.0
    avg_loss_r = sum(losses) / len(losses) if losses else 1.0
    return win_rate, avg_win_r, max(avg_loss_r, 1e-9)


def _pooled_edge_from_wf(wf_results) -> tuple[float, float, float] | None:
    """Trade-weighted OOS edge. Degraded fallback (used only when the journal is
    empty): pools GROSS per-side R, so the resulting MC ruin is mildly optimistic
    vs SPEC-009 S11.2's net-R ideal. The gate's cost-aware teeth are the per-fold
    net-EV criterion (S11.1), which is unaffected; the primary edge is the journal.
    """
    valid = [w for w in wf_results if not w.skipped]
    total = sum(w.out_of_sample_metrics.get("n_trades", 0) for w in valid)
    if total <= 0:
        return None
    win_rate = sum(w.out_of_sample_metrics["win_rate"] * w.out_of_sample_metrics["n_trades"] for w in valid) / total
    avg_win_r = _weighted(valid, "avg_win_r", total)
    avg_loss_r = _weighted(valid, "avg_loss_r", total)
    return win_rate, avg_win_r, max(avg_loss_r, 1e-9)


def _weighted(windows, key, total) -> float:
    return sum(w.out_of_sample_metrics.get(key, 0.0) * w.out_of_sample_metrics.get("n_trades", 0) for w in windows) / total


def _load_journal_records(db_path: str) -> list[ArchetypeTradeRecord]:
    """Read the Story-01 trade journal into archetype records (empty on any DB error)."""
    try:
        db = DatabaseManager(db_path)
        rows = journal_repo.get_journal_entries(db, limit=100_000)
    except Exception as exc:
        log.warning("No journal data at %s (%s) — archetype study inconclusive", db_path, exc)
        return []
    return [_to_record(row) for row in rows]


def _to_record(row: dict) -> ArchetypeTradeRecord:
    return ArchetypeTradeRecord(
        setup_type=_map_setup_type(row.get("setup_id")),
        exit_style=_map_exit_style(row.get("exit_reason")),
        r_multiple=float(row.get("realized_R") or 0.0),
        mae_r=float(row.get("mae_R") or 0.0),
        mfe_r=float(row.get("mfe_R") or 0.0),
        regime=(row.get("regime") or "UNKNOWN"),
    )


def _map_setup_type(setup_id: str | None) -> str:
    text = (setup_id or "").lower()
    for needle, archetype in (("trend", "trend"), ("break", "breakout"), ("bos", "breakout"),
                              ("revert", "mean_reversion"), ("mean", "mean_reversion"),
                              ("range", "mean_reversion"), ("fund", "funding_arb"), ("arb", "funding_arb")):
        if needle in text:
            return archetype
    return "other"


def _map_exit_style(exit_reason: str | None) -> str:
    text = (exit_reason or "").lower()
    for needle, style in (("stop", "stop_only"), ("target", "fixed_target"),
                          ("trail", "trailing"), ("chandelier", "trailing"), ("time", "time_exit")):
        if needle in text:
            return style
    return "other"


def _write_report(args, cfg, mc_result, wf_results, archetype_report, decision):
    run_store = RunStore(args.run_db)
    run_store.initialize()
    return ReportWriter(run_store=run_store).write(
        out_dir=args.out_dir,
        mc_result=mc_result,
        wf_results=wf_results,
        archetype_report=archetype_report,
        gate_decision=decision,
        config_snapshot={"risk_pct": args.risk_pct, "n_sims": args.n_sims,
                         "window_days": args.window_days, "step_days": args.step_days},
        code_version=_code_version(),
    )


def _print_report(decision, mc_result, wf_results, archetype_report, edge_source, paths) -> None:
    valid = [w for w in wf_results if not w.skipped]
    verdict = "APPROVED" if decision.approved else "REJECTED"
    lines = [
        "",
        "=" * 64,
        f"  HL EXIT ENGINE — PRE-LIVE VALIDATION GATE: {verdict}",
        "=" * 64,
        f"  Edge source: {edge_source}",
        "  Risk of ruin (Monte Carlo, SPEC-009 S11.2):",
        f"    P(dd>10%)   = {mc_result.p_ruin_10pct:.4f}",
        f"    P(dd>20%)   = {mc_result.p_ruin_20pct:.4f}",
        f"    P(ruin@50%) = {mc_result.p_ruin_50pct:.4f}",
        f"    EV/trade    = {mc_result.ev_per_trade_r:+.4f} R",
        f"  Walk-forward: {len(wf_results)} folds, {len(valid)} valid (SPEC-009 S11.1)",
        f"  Archetype cells: {len(archetype_report.by_key)}",
        "  Gate reasons:",
    ]
    lines += [f"    - {reason}" for reason in decision.reasons]
    lines += [
        f"  Report:  {paths.summary_json}",
        f"  Equity:  {paths.equity_csv}",
        "=" * 64,
        "",
    ]
    print("\n".join(lines))


def _code_version() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def _to_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="HL Exit Engine pre-live validation gate (SPEC-009 S11)")
    parser.add_argument("--symbols", nargs="+", default=["BTC", "ETH"])
    parser.add_argument("--start", type=_to_date, default=_to_date("2025-01-01"))
    parser.add_argument("--end", type=_to_date, default=_to_date("2025-03-31"))
    parser.add_argument("--risk-pct", type=float, default=0.01, dest="risk_pct")
    parser.add_argument("--window-days", type=int, default=30, dest="window_days")
    parser.add_argument("--step-days", type=int, default=7, dest="step_days")
    parser.add_argument("--n-sims", type=int, default=10_000, dest="n_sims")
    parser.add_argument("--k-atr", type=float, default=2.0, dest="k_atr")
    parser.add_argument("--target-r", type=float, default=2.0, dest="target_r")
    parser.add_argument("--data-dir", default="data/raw/hyperliquid", dest="data_dir")
    parser.add_argument("--db-path", default="data/polyscalper.db", dest="db_path")
    parser.add_argument("--run-db", default="data/validation_runs.db", dest="run_db")
    parser.add_argument("--out-dir", default="reports/validation", dest="out_dir")
    parser.add_argument("--config", default=None)
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
