#!/usr/bin/env python
"""Tier 0 — HTF cost-sensitivity sanity screen (thesis triage, ZERO promotion weight).

Drives ``run_backtest.py`` over the brief's run matrix (strategy × timeframe × cost)
for BTC-USD and ETH-USD via Yahoo (gates-OFF), collects per-cell metrics, and outputs
a triage table (kill/keep verdict against PF ≥ 1.5 at the honest B-scenario).

Usage (from repo root):
    python scripts/run_tier0_screen.py [--dry-run] [--output-dir data/research/tier0]

Flags:
    --dry-run     Print the run matrix and exit without fetching any data.
    --output-dir  Where to write the CSV results (default: data/research/tier0).
    --start       Override the default start date (e.g. 2015-01-01).
    --end         Override the default end date (e.g. 2024-12-31).
    --capital     Starting capital USD per run (default: 10000).

Honest-cost model (brief §Why 2):
    Scenario A: 2.5 fee + 3.5 slip bps/leg = 12 bps round trip (documented floor)
    Scenario B: 4.5 fee + 3.5 slip bps/leg = 16 bps round trip (SME base-tier honest)
    Scenario C: 3.8 fee + 3.5 slip bps/leg = 14.6 bps round trip (Silver-tier staking)

Research boundary: this script MUST NOT import agents/, executor/, or scripts/run_hl.py.
All output writes to data/research/tier0/ only — never data/hl_trading.db.

Numbers-honesty note (HL PR-25 slice 2 / P3 derivation-site survey): ``pf`` and
``net_pnl`` below are computed ad hoc from ``result.equity_curve`` /
``result.trade_ledger`` directly, NOT from ``backtest.run_metrics`` — this
triage screen predates that service and shares its pre-B1 equity-staleness
history (a run ending mid-position could read a stale final equity point on an
older checkout). These numbers are DELIBERATELY UNAUDITED (ZERO promotion
weight, per the module docstring above) and may diverge from the canonical
``run_metrics`` read of the SAME run — that is expected, not a bug to reconcile
here; do not promote off this screen's PF/net_pnl.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
from dataclasses import dataclass
from typing import Optional

import pandas as pd

# Self-insert src/ on path so backtest modules are importable when run directly.
_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(_SCRIPTS_DIR)
sys.path.insert(0, os.path.join(_REPO_ROOT, "src"))

from backtest import reports
from backtest.pipeline_backtester import (
    PipelineBacktester,
    default_backtest_config,
)
from backtest.yahoo_source import YahooDataSource
from storage import hl_fills_repo
from storage.database import DatabaseManager

# ---------------------------------------------------------------------------
# Constants (brief-locked)
# ---------------------------------------------------------------------------

#: Quant minimum sample below which a cell is flagged UNDERPOWERED.
MIN_SAMPLE = 3_000

#: PF threshold for a KEEP verdict (ratified RESEARCH-001 bar).
PF_KEEP_THRESHOLD = 1.5

#: Mandatory disclaimer — printed in all output so results cannot be mis-read as
#: promotion evidence (brief AC4).
BANNER = (
    "=" * 78 + "\n"
    "  THESIS SCREEN — Yahoo gates-OFF — ZERO promotion weight.\n"
    "  Promotion requires Tier 2 (CPCV + L2 archive + VPIN). See RESEARCH-001 §5.\n"
    "=" * 78
)

# ---------------------------------------------------------------------------
# Cost scenarios (brief §Why 2 + AC2)
# ---------------------------------------------------------------------------

_COST_SCENARIOS: dict[str, dict[str, float]] = {
    # A: documented floor (current harness assumption)
    "A": {"taker_fee_bps": 2.5, "slippage_bps": 3.5},
    # B: SME base-tier honest (the decisive scenario — KEEP requires B clearance)
    "B": {"taker_fee_bps": 4.5, "slippage_bps": 3.5},
    # C: Silver-tier staking (15% taker discount)
    "C": {"taker_fee_bps": 3.8, "slippage_bps": 3.5},
}

# ---------------------------------------------------------------------------
# Run matrix
# ---------------------------------------------------------------------------

_STRATEGIES = [
    "hl_trend_continuation",  # live 1m bleeder — does it survive re-basing?
    "hl_range_reversion",     # existing 1d GO — holds lower on the ladder?
    "hl_v_reversal",          # existing 1d GO
    "hl_ewmac",               # existing 1d GO
]

_TIMEFRAMES = ["15m", "1h", "4h", "1d"]  # 1d = control row

_SYMBOLS = ["BTC-USD", "ETH-USD"]

# Yahoo interval → yfinance ticker interval string
_YF_INTERVAL: dict[str, str] = {
    "15m": "15m",
    "1h": "1h",
    "4h": "1h",   # yfinance has no native 4h; we use 1h and the runner pads below
    "1d": "1d",
}

# Default history windows per timeframe (longest Yahoo provides)
_DEFAULT_WINDOW: dict[str, tuple[str, str]] = {
    "15m": ("2023-01-01", "2024-12-31"),   # yfinance 15m limited to ~60 days by default; use max ~2y
    "1h":  ("2020-01-01", "2024-12-31"),
    "4h":  ("2020-01-01", "2024-12-31"),
    "1d":  ("2015-01-01", "2024-12-31"),
}

# yfinance limits intraday history; actual start may be clipped by the API.
_INTRADAY_TF = {"15m", "1h", "4h"}


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class CellResult:
    """One row in the triage table: (strategy × timeframe × cost × symbol)."""
    strategy: str
    timeframe: str
    cost_scenario: str
    symbol: str
    pf: float
    net_pnl: float
    n_trades: int
    win_rate: float
    max_dd: float
    flag: str                  # KEEP / MARGINAL / STAKING-DEPENDENT / KILL / ERROR
    underpowered: bool
    data_start: str
    data_end: str


# ---------------------------------------------------------------------------
# Core metrics helpers
# ---------------------------------------------------------------------------

def compute_profit_factor(pnl: pd.Series) -> float:
    """Gross profit / gross loss from a net-P&L series.

    Returns 0.0 for an empty series; float('inf') when there are no losses.
    """
    if pnl.empty:
        return 0.0
    gross_wins = float(pnl[pnl > 0].sum())
    gross_losses = float((-pnl[pnl < 0]).sum())
    if gross_losses == 0.0:
        return float("inf") if gross_wins > 0.0 else 0.0
    return gross_wins / gross_losses


def triage_flag(
    pf_a: float,
    pf_b: float,
    pf_c: Optional[float],
) -> str:
    """Classify a (strategy × timeframe) pair per brief AC3 verdict logic.

    KEEP              — clears PF ≥ 1.5 at scenario B (honest cost)
    MARGINAL          — clears at A only (under-charging)
    STAKING-DEPENDENT — clears only with staking discount (C)
    KILL              — fails at all scenarios
    """
    if pf_b >= PF_KEEP_THRESHOLD:
        return "KEEP"
    if pf_a >= PF_KEEP_THRESHOLD:
        return "MARGINAL"
    if pf_c is not None and pf_c >= PF_KEEP_THRESHOLD:
        return "STAKING-DEPENDENT"
    return "KILL"


# ---------------------------------------------------------------------------
# Single-cell runner
# ---------------------------------------------------------------------------

def _run_cell(
    strategy: str,
    timeframe: str,
    cost_scenario: str,
    symbol: str,
    start: str,
    end: str,
    capital: float,
    db_path: str,
) -> CellResult:
    """Run the backtester for one (strategy, timeframe, cost_scenario, symbol) cell."""
    costs = _COST_SCENARIOS[cost_scenario]
    yf_interval = _YF_INTERVAL[timeframe]

    config = default_backtest_config(bar_interval=timeframe)
    config["taker_fee_bps"] = costs["taker_fee_bps"]
    config["slippage_bps"] = costs["slippage_bps"]

    db = DatabaseManager(db_path)
    hl_fills_repo.initialize_journal(db)

    source = YahooDataSource(symbol=symbol, start=start, end=end, interval=yf_interval)
    bt = PipelineBacktester(
        config=config,
        capital_usd=capital,
        variant=f"bt_tier0_{strategy}_{timeframe}_{cost_scenario}",
    )
    result = bt.run(strategy, source, db=db)

    final_equity = float(result.equity_curve.iloc[-1])
    net_pnl = final_equity - capital

    closed_trades = result.trade_ledger[result.trade_ledger["realized_pnl_usd"] != 0.0]
    n_trades = len(closed_trades)
    pnl_series = closed_trades["realized_pnl_usd"].astype(float) if not closed_trades.empty else pd.Series([], dtype=float)
    pf = compute_profit_factor(pnl_series)
    metrics = reports.compute_metrics(result)

    return CellResult(
        strategy=strategy,
        timeframe=timeframe,
        cost_scenario=cost_scenario,
        symbol=symbol,
        pf=pf,
        net_pnl=net_pnl,
        n_trades=n_trades,
        win_rate=metrics.win_rate,
        max_dd=metrics.max_dd,
        flag="",           # filled by caller after all scenarios run
        underpowered=(n_trades < MIN_SAMPLE),
        data_start=start,
        data_end=end,
    )


# ---------------------------------------------------------------------------
# Pooling across symbols & verdict assembly
# ---------------------------------------------------------------------------

def _pool_cells(cells: list[CellResult]) -> CellResult:
    """Merge per-symbol cells for the same (strategy, timeframe, cost_scenario)."""
    assert cells, "must have at least one cell to pool"
    if len(cells) == 1:
        return cells[0]
    total_pnl = sum(c.net_pnl for c in cells)
    total_n = sum(c.n_trades for c in cells)
    avg_wr = sum(c.win_rate for c in cells) / len(cells)
    max_dd = max(c.max_dd for c in cells)
    # Pool PF: compute aggregate gross wins/losses from individual n + wr + avg_pnl
    # Since we don't have per-trade series across symbols, use sum of net P&L
    # as a heuristic — we re-emit per-symbol rows in the CSV anyway.
    # The pooled PF approximation is used only for the aggregate flag row.
    gross_wins = sum(c.pf * (c.net_pnl / (1 + c.pf) if c.pf != float("inf") else c.net_pnl)
                     for c in cells if c.net_pnl > 0)
    gross_losses = sum((-c.net_pnl) for c in cells if c.net_pnl < 0)
    pooled_pf = (gross_wins / gross_losses) if gross_losses > 0.0 else (
        float("inf") if gross_wins > 0.0 else 0.0
    )
    return CellResult(
        strategy=cells[0].strategy,
        timeframe=cells[0].timeframe,
        cost_scenario=cells[0].cost_scenario,
        symbol="POOLED",
        pf=pooled_pf,
        net_pnl=total_pnl,
        n_trades=total_n,
        win_rate=avg_wr,
        max_dd=max_dd,
        flag="",
        underpowered=(total_n < MIN_SAMPLE),
        data_start=cells[0].data_start,
        data_end=cells[0].data_end,
    )


# ---------------------------------------------------------------------------
# Main sweep
# ---------------------------------------------------------------------------

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Tier 0 HTF cost-sensitivity sanity screen.")
    p.add_argument("--dry-run", action="store_true", help="print matrix and exit, no data fetch")
    p.add_argument("--output-dir", default="data/research/tier0", help="CSV output directory")
    p.add_argument("--capital", type=float, default=10_000.0, help="starting capital per run")
    p.add_argument("--start", default=None, help="override start date (ISO, overrides per-TF defaults)")
    p.add_argument("--end", default=None, help="override end date (ISO, overrides per-TF defaults)")
    return p.parse_args(argv)


def _print_matrix() -> None:
    print("Run matrix:")
    print(f"  Strategies: {', '.join(_STRATEGIES)}")
    print(f"  Timeframes: {', '.join(_TIMEFRAMES)}")
    print(f"  Cost scenarios: {', '.join(_COST_SCENARIOS)}")
    print(f"  Symbols: {', '.join(_SYMBOLS)}")
    total = len(_STRATEGIES) * len(_TIMEFRAMES) * len(_COST_SCENARIOS) * len(_SYMBOLS)
    print(f"  Total cells: {total}")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    print(BANNER)
    print()
    _print_matrix()

    if args.dry_run:
        print("\n[dry-run] Exiting without running any backtest cells.")
        return 0

    os.makedirs(args.output_dir, exist_ok=True)
    csv_path = os.path.join(args.output_dir, "tier0_results.csv")

    # Accumulate raw rows (one per symbol per cell), then assemble pooled verdict rows.
    all_raw: list[CellResult] = []

    # Key: (strategy, timeframe) → {scenario: pooled_cell}
    pooled_by_key: dict[tuple[str, str], dict[str, CellResult]] = {}

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "tier0_screen.db")

        for strategy in _STRATEGIES:
            for timeframe in _TIMEFRAMES:
                key = (strategy, timeframe)
                pooled_by_key[key] = {}
                start_date, end_date = _DEFAULT_WINDOW[timeframe]
                if args.start:
                    start_date = args.start
                if args.end:
                    end_date = args.end

                for cost_scenario in _COST_SCENARIOS:
                    symbol_cells: list[CellResult] = []
                    for symbol in _SYMBOLS:
                        label = f"  {strategy} / {timeframe} / scenario {cost_scenario} / {symbol}"
                        print(f"\nRunning: {label} [{start_date} → {end_date}]")
                        try:
                            cell = _run_cell(
                                strategy=strategy,
                                timeframe=timeframe,
                                cost_scenario=cost_scenario,
                                symbol=symbol,
                                start=start_date,
                                end=end_date,
                                capital=args.capital,
                                db_path=db_path,
                            )
                            symbol_cells.append(cell)
                            all_raw.append(cell)
                            power_tag = " [UNDERPOWERED]" if cell.underpowered else ""
                            print(f"    N={cell.n_trades}  PF={cell.pf:.3f}  "
                                  f"net={cell.net_pnl:+.2f}  WR={cell.win_rate:.1%}  "
                                  f"maxDD={cell.max_dd:.1%}{power_tag}")
                        except Exception as exc:  # noqa: BLE001
                            print(f"    ERROR: {exc}")
                            err_cell = CellResult(
                                strategy=strategy,
                                timeframe=timeframe,
                                cost_scenario=cost_scenario,
                                symbol=symbol,
                                pf=0.0,
                                net_pnl=0.0,
                                n_trades=0,
                                win_rate=0.0,
                                max_dd=0.0,
                                flag="ERROR",
                                underpowered=True,
                                data_start=start_date,
                                data_end=end_date,
                            )
                            symbol_cells.append(err_cell)
                            all_raw.append(err_cell)

                    pooled = _pool_cells(symbol_cells)
                    pooled_by_key[key][cost_scenario] = pooled

    # ---------------------------------------------------------------------------
    # Assemble triage verdicts for each (strategy, timeframe) pair
    # ---------------------------------------------------------------------------
    print()
    print(BANNER)
    print()
    print(f"{'Strategy':<28} {'TF':<5} {'Scen':>5} {'PF':>7} {'Net P&L':>9} "
          f"{'N':>6} {'WR':>6} {'maxDD':>7} {'Flag':<22} {'Note'}")
    print("-" * 110)

    verdict_rows: list[dict] = []

    for strategy in _STRATEGIES:
        for timeframe in _TIMEFRAMES:
            key = (strategy, timeframe)
            scenario_cells = pooled_by_key.get(key, {})

            pf_a = scenario_cells.get("A", CellResult(strategy, timeframe, "A", "POOLED",
                                                        0.0, 0.0, 0, 0.0, 0.0, "", True, "", "")).pf
            pf_b = scenario_cells.get("B", CellResult(strategy, timeframe, "B", "POOLED",
                                                        0.0, 0.0, 0, 0.0, 0.0, "", True, "", "")).pf
            pf_c = scenario_cells.get("C", None)
            pf_c_val = pf_c.pf if pf_c is not None else None

            flag = triage_flag(pf_a=pf_a, pf_b=pf_b, pf_c=pf_c_val)

            # Emit one row per scenario in the triage table for transparency
            for scen_id, scen_cell in scenario_cells.items():
                scen_cell.flag = flag if scen_id == "B" else f"({flag})"
                note = "[UNDERPOWERED]" if scen_cell.underpowered else ""
                print(
                    f"{strategy:<28} {timeframe:<5} {scen_id:>5} "
                    f"{scen_cell.pf:7.3f} {scen_cell.net_pnl:+9.2f} "
                    f"{scen_cell.n_trades:6d} {scen_cell.win_rate:6.1%} "
                    f"{scen_cell.max_dd:7.1%}  {scen_cell.flag:<22} {note}"
                )
                verdict_rows.append({
                    "strategy": strategy,
                    "timeframe": timeframe,
                    "cost_scenario": scen_id,
                    "symbol": scen_cell.symbol,
                    "pf": round(scen_cell.pf, 4) if scen_cell.pf != float("inf") else 9999.0,
                    "net_pnl": round(scen_cell.net_pnl, 2),
                    "n_trades": scen_cell.n_trades,
                    "win_rate": round(scen_cell.win_rate, 4),
                    "max_dd": round(scen_cell.max_dd, 4),
                    "flag": scen_cell.flag,
                    "underpowered": scen_cell.underpowered,
                    "data_start": scen_cell.data_start,
                    "data_end": scen_cell.data_end,
                })

    print()

    # ---------------------------------------------------------------------------
    # Survivor set (KEEP only at scenario B)
    # ---------------------------------------------------------------------------
    survivors = [
        r for r in verdict_rows
        if r["cost_scenario"] == "B" and r["flag"] == "KEEP"
    ]
    print("SURVIVOR SET (KEEP @ scenario B — 16 bps honest round trip):")
    if survivors:
        for s in survivors:
            print(f"  {s['strategy']:<28} {s['timeframe']:<5}  PF={s['pf']:.3f}")
    else:
        print("  (none — all cells KILL / MARGINAL / STAKING-DEPENDENT at honest cost)")

    print()
    print("GOVERNANCE NOTE: The harness default is 12 bps (scenario A, 2.5 fee + 3.5 slip).")
    print("The SME-doc-verified HL base-tier taker is 4.5 bps/leg (scenario B, 16 bps RT).")
    print("ACTION REQUIRED: Dave must decide whether to update the harness default from")
    print("12 bps → 16 bps before any Tier 2 (CPCV/archive) runs proceed.")
    print("Recommendation: adopt scenario B as the new floor (RESEARCH-001 §Why 2).")

    # ---------------------------------------------------------------------------
    # Write CSV
    # ---------------------------------------------------------------------------
    if verdict_rows:
        with open(csv_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(verdict_rows[0].keys()))
            writer.writeheader()
            writer.writerows(verdict_rows)
        print(f"\nCSV written: {csv_path}")

    # Also write per-symbol raw breakdown
    raw_path = os.path.join(args.output_dir, "tier0_per_symbol.csv")
    raw_dicts = [
        {
            "strategy": c.strategy,
            "timeframe": c.timeframe,
            "cost_scenario": c.cost_scenario,
            "symbol": c.symbol,
            "pf": round(c.pf, 4) if c.pf != float("inf") else 9999.0,
            "net_pnl": round(c.net_pnl, 2),
            "n_trades": c.n_trades,
            "win_rate": round(c.win_rate, 4),
            "max_dd": round(c.max_dd, 4),
            "flag": c.flag,
            "underpowered": c.underpowered,
            "data_start": c.data_start,
            "data_end": c.data_end,
        }
        for c in all_raw
    ]
    if raw_dicts:
        with open(raw_path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(raw_dicts[0].keys()))
            writer.writeheader()
            writer.writerows(raw_dicts)
        print(f"Per-symbol CSV: {raw_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
