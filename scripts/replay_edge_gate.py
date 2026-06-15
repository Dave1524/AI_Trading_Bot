"""Offline edge-vs-cost gate replay — the daily leading indicator (HL trade analysis
2026-06-15 §4/§8).

Recomputes, over historical ``hl_fills``, what each candidate entry gate WOULD have
kept and what the surviving book nets in dollars. Entry-side changes (REC 1 cost gate,
REC 3 confidence filter) cannot be A/B'd by the live shadow bookkeeper — a trade the
gate rejects was never taken, so there is no counterfactual to journal. This replay is
the substitute: it answers "did tightening the gate turn the kept set net-positive?"
directly from realized fills, with no engine change. Re-run daily; when the kept set
flips net-positive the entry actually has edge (the only durable signal).

Pure core (``tp1_bps`` / ``rr_ratio`` / ``passes_gate`` / ``summarize`` / ``run_scenarios``)
operates on plain row dicts so it is unit-tested without a database. The I/O shell reads
``hl_fills`` (the authoritative $ source — ``net_pnl_usd``; ``realized_R`` in the journal
is GROSS of fees) and prints the §4 what-if table plus a by-setup breakdown.

Usage:
    python scripts/replay_edge_gate.py [--db data/hl_trading.db]
                                       [--since-ms 1781481600000]
                                       [--min-tp1-bps 24]      # add one custom scenario
"""

from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

_BPS = 10_000.0


def _default_db_path() -> str:
    """Canonical HL SQLite path (mirrors run_hl.py / report_shadow_ab.py)."""
    return os.environ.get("HL_SQLITE_PATH", "data/hl_trading.db")


# ── pure core ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Scenario:
    """One candidate gate. A row is kept when it clears every active filter."""

    name: str
    min_tp1_bps: float = 0.0
    min_rr: float = 0.0
    drop_setups: tuple[str, ...] = ()


@dataclass(frozen=True)
class Summary:
    n: int
    gross_usd: float
    fees_usd: float
    net_usd: float

    @property
    def avg_net_usd(self) -> float:
        return self.net_usd / self.n if self.n else 0.0


def tp1_bps(row: dict) -> float | None:
    """Distance from fill to TP1 (target_px) in bps; None when unmeasurable."""
    fill = _num(row.get("fill_px"))
    target = _num(row.get("target_px"))
    if fill is None or target is None or fill <= 0:
        return None
    return abs(target - fill) / fill * _BPS


def rr_ratio(row: dict) -> float | None:
    """Reward:risk = |target − fill| / |fill − stop|; None when unmeasurable."""
    fill = _num(row.get("fill_px"))
    target = _num(row.get("target_px"))
    stop = _num(row.get("stop_loss_px"))
    if fill is None or target is None or stop is None:
        return None
    risk = abs(fill - stop)
    if risk <= 0:
        return None
    return abs(target - fill) / risk


def passes_gate(row: dict, scenario: Scenario) -> bool:
    """True when ``row`` survives ``scenario``'s filters. A row that cannot be
    measured for an active threshold is dropped (treated as failing) — a target
    we can't price is exactly the sub-edge case the gate exists to remove."""
    if row.get("setup_id") in scenario.drop_setups:
        return False
    if scenario.min_tp1_bps > 0:
        bps = tp1_bps(row)
        if bps is None or bps < scenario.min_tp1_bps:
            return False
    if scenario.min_rr > 0:
        rr = rr_ratio(row)
        if rr is None or rr < scenario.min_rr:
            return False
    return True


def summarize(rows: list[dict]) -> Summary:
    """Sum gross / fees / net $ over ``rows`` (fills are authoritative for $)."""
    gross = sum(_num(r.get("gross_pnl_usd")) or 0.0 for r in rows)
    fees = sum(_num(r.get("fee_usd")) or 0.0 for r in rows)
    net = sum(_num(r.get("net_pnl_usd")) or 0.0 for r in rows)
    return Summary(n=len(rows), gross_usd=gross, fees_usd=fees, net_usd=net)


def run_scenarios(rows: list[dict], scenarios: tuple[Scenario, ...]) -> list[tuple[Scenario, Summary]]:
    """Apply each scenario's gate to ``rows`` and summarize the kept set."""
    return [(s, summarize([r for r in rows if passes_gate(r, s)])) for s in scenarios]


def by_setup(rows: list[dict]) -> dict[str, Summary]:
    """Baseline summary grouped by setup_id (shows which setup is the bleeder)."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(str(r.get("setup_id") or "unknown"), []).append(r)
    return {setup: summarize(rs) for setup, rs in groups.items()}


_CSV_FIELDS = [
    "run_at", "total_n", "baseline_net_usd", "shipped_floor_bps",
    "shipped_n", "shipped_net_usd", "trend_continuation_net_usd",
]


def summary_row(rows: list[dict], floor_bps: float, run_at: str) -> dict:
    """One daily-trend row: baseline vs the shipped-gate kept set vs the
    trend_continuation bleeder. Tail this over days — shipped_net_usd climbing to /
    holding above 0 is the leading indicator the surviving entries have edge."""
    base = summarize(rows)
    shipped = summarize(
        [r for r in rows if passes_gate(r, Scenario("shipped", min_tp1_bps=floor_bps))]
    )
    tc = by_setup(rows).get("hl_trend_continuation", Summary(0, 0.0, 0.0, 0.0))
    return {
        "run_at": run_at,
        "total_n": base.n,
        "baseline_net_usd": round(base.net_usd, 4),
        "shipped_floor_bps": round(floor_bps, 1),
        "shipped_n": shipped.n,
        "shipped_net_usd": round(shipped.net_usd, 4),
        "trend_continuation_net_usd": round(tc.net_usd, 4),
    }


def append_csv(path: str, row: dict) -> None:
    """Append ``row`` to the trend CSV, writing the header for a new file."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    is_new = not p.exists()
    with p.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
        if is_new:
            writer.writeheader()
        writer.writerow(row)


def _num(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


# ── scenario set ──────────────────────────────────────────────────────────────


def default_scenarios(shipped_floor_bps: float, extra_tp1_bps: float | None = None) -> tuple[Scenario, ...]:
    """The §4 what-if set + the shipped gate's effective floor + an optional custom one."""
    scenarios = [
        Scenario("baseline (keep all)"),
        Scenario("TP1 >= 15 bips", min_tp1_bps=15.0),
        Scenario("TP1 >= 20 bips", min_tp1_bps=20.0),
        Scenario(f"shipped gate: TP1 >= {shipped_floor_bps:.0f} bips", min_tp1_bps=shipped_floor_bps),
        Scenario("RR >= 1.5", min_rr=1.5),
        Scenario("drop trend_continuation", drop_setups=("hl_trend_continuation",)),
    ]
    if extra_tp1_bps is not None:
        scenarios.append(Scenario(f"custom: TP1 >= {extra_tp1_bps:.0f} bips", min_tp1_bps=extra_tp1_bps))
    return tuple(scenarios)


def shipped_floor_bps() -> float:
    """The live gate's effective TP1 floor = min_ratio × round_trip_bps. Read from the
    shipped config so this scenario tracks the default; falls back to 24.0 on import error."""
    try:
        from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG as cfg
    except Exception:
        return 24.0
    return float(cfg.get("edge_vs_cost_min_ratio", 2.0)) * float(cfg.get("edge_vs_cost_round_trip_bps", 12.0))


# ── I/O shell ───────────────────────────────────────────────────────────────


def load_fills(db_path: str, since_ms: int | None = None) -> list[dict]:
    """Read CLOSED fills (net_pnl_usd populated) from hl_fills, newest-window first."""
    where = "WHERE net_pnl_usd IS NOT NULL"
    params: tuple = ()
    if since_ms is not None:
        where += " AND ts >= ?"
        params = (since_ms,)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.execute(f"SELECT * FROM hl_fills {where} ORDER BY ts", params)
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def _fmt(s: Summary, total_n: int) -> str:
    pct = (s.n / total_n * 100.0) if total_n else 0.0
    return (f"n={s.n:4d} ({pct:4.0f}%)  gross=${s.gross_usd:+7.2f}  "
            f"fees=${s.fees_usd:6.2f}  net=${s.net_usd:+7.2f}  avg=${s.avg_net_usd:+.4f}")


def run(
    db_path: str,
    since_ms: int | None,
    extra_tp1_bps: float | None,
    csv_path: str | None = None,
) -> None:
    rows = load_fills(db_path, since_ms)
    floor = shipped_floor_bps()

    print("=" * 78)
    print("  HL EDGE-GATE REPLAY  (offline what-if over realized hl_fills — $ truth)")
    print("=" * 78)
    print(f"  DB:            {db_path}")
    print(f"  since_ms:      {since_ms if since_ms is not None else '(all)'}")
    print(f"  Closed fills:  {len(rows)}")
    print(f"  Shipped gate floor: {floor:.0f} bips on TP1 (min_ratio × round_trip_bps)")
    print()

    # Trend row first, so an empty-window day still logs a zero row (like the EOD
    # all-zero snapshot) and the daily timer never silently skips a day.
    if csv_path:
        run_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        append_csv(csv_path, summary_row(rows, floor, run_at))
        print(f"  Trend row appended -> {csv_path}")
        print()

    if not rows:
        print("  No closed fills in window. Nothing to replay.")
        return

    base_n = len(rows)
    print("── GATE WHAT-IF (kept set net $) ───────────────────────────────────────────")
    for scenario, summ in run_scenarios(rows, default_scenarios(floor, extra_tp1_bps)):
        print(f"  {scenario.name:<32s} {_fmt(summ, base_n)}")
    print()

    print("── BY SETUP (baseline) ─────────────────────────────────────────────────────")
    for setup, summ in sorted(by_setup(rows).items(), key=lambda kv: kv[1].n, reverse=True):
        print(f"  {setup:<32s} {_fmt(summ, base_n)}")
    print()
    print("  Net-positive kept set => the surviving entries have edge. Re-run daily;")
    print("  pair with scripts/report_shadow_ab.py for the exit-side (runner-trail) A/B.")
    print("=" * 78)


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline edge-vs-cost gate replay over hl_fills")
    parser.add_argument("--db", default=_default_db_path(),
                        help="SQLite path (default: $HL_SQLITE_PATH or data/hl_trading.db)")
    parser.add_argument("--since-ms", type=int, default=None,
                        help="Only include fills with ts >= this value (ms)")
    parser.add_argument("--min-tp1-bps", type=float, default=None,
                        help="Add one custom TP1-distance scenario at this bips floor")
    parser.add_argument("--csv", default=None,
                        help="Append a daily-trend summary row to this CSV (e.g. data/edge_gate_replay.csv)")
    args = parser.parse_args()

    if not Path(args.db).exists():
        print(f"ERROR: database not found: {args.db}", file=sys.stderr)
        sys.exit(1)
    run(db_path=args.db, since_ms=args.since_ms, extra_tp1_bps=args.min_tp1_bps, csv_path=args.csv)


if __name__ == "__main__":
    main()
