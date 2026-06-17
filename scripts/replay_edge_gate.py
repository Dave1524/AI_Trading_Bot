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

Phase 1 (HL structural-R) adds per-fill ``captured_bps`` (realized fill->exit move),
``stop_bps``, and ``structural_target_distance_bps`` (realized target vs the arithmetic
``min_r`` × stop multiple). REALIZED-FILL CAVEAT: these grade trades that WERE taken — the
closer-target geometry and fee_R collapse show up directly, but the FILL RATE of the
never-taken structural exits cannot be simulated here (a trade the new target would have
caught but the old one missed has no counterfactual row). That requires a paper soak; this
replay only confirms the geometry and the dollar arithmetic on the realized book.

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
    # R-space gate (Phase 0 instrumentation): keep rows whose modeled net_R at
    # ``round_trip_bps`` clears ``min_net_r``. round_trip_bps is the assumed
    # round-trip cost model for fee_R/net_R in THIS scenario (5 realized / 12 gate /
    # 15 live-stress). None disables the net_R filter (the default).
    min_net_r: float | None = None
    round_trip_bps: float = 5.0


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


def stop_bps(row: dict) -> float | None:
    """Distance from fill to protective stop in bps; None when unmeasurable.

    This is the denominator of R-space: a fill's risk leg. Tight stops (small
    stop_bps) make a fixed round-trip fee enormous in R (fee_R = round_trip_bps /
    stop_bps) — the Phase 0 keystone the replay exists to expose."""
    fill = _num(row.get("fill_px"))
    stop = _num(row.get("stop_loss_px"))
    if fill is None or stop is None or fill <= 0:
        return None
    return abs(fill - stop) / fill * _BPS


def captured_bps(row: dict) -> float | None:
    """REALIZED move captured fill -> exit, in bps, sign-adjusted by side.

    Positive = favorable (LONG exited above fill / SHORT below). This is the
    Phase-1 dollar-lever proof on realized fills: did the structural target raise
    the gross bps captured per trade toward / over the ~5 bps round-trip fee?
    None when ``fill_px``/``exit_px`` are missing. CAVEAT: this is the move on
    trades that WERE taken; it cannot show the fill rate of never-taken structural
    exits — that needs a paper soak (see header)."""
    fill = _num(row.get("fill_px"))
    exit_px = _num(row.get("exit_px"))
    if fill is None or exit_px is None or fill <= 0:
        return None
    move = (exit_px - fill) if str(row.get("side", "")).upper().startswith("L") else (fill - exit_px)
    return move / fill * _BPS


def arithmetic_target_bps(row: dict, min_r: float = 1.5) -> float | None:
    """The ARITHMETIC target distance (``min_r`` × stop) in bps — the pre-Phase-1
    target geometry, for the structure-vs-arithmetic comparison.

    None when the stop leg is unmeasurable. Note this is the modeled arithmetic
    target, not a realized fill — it reconstructs what the old planner would have
    aimed at given this fill's stop distance."""
    sb = stop_bps(row)
    if sb is None:
        return None
    return min_r * sb


def structural_target_distance_bps(row: dict, min_r: float = 1.5) -> float | None:
    """Realized (structural) target distance minus the arithmetic one, in bps.

    Negative => the realized target sat CLOSER than the arithmetic ``min_r`` × stop
    multiple — the reachable-target geometry Phase 1 introduces (aim at a real
    level price can reach rather than an overshooting multiple). Uses the row's
    ``target_px`` (the realized/placed first target) as the structural leg. None
    when either leg is unmeasurable."""
    structural = tp1_bps(row)
    arithmetic = arithmetic_target_bps(row, min_r)
    if structural is None or arithmetic is None:
        return None
    return structural - arithmetic


def risk_usd(row: dict) -> float | None:
    """Initial $ risk of the position = stop_distance_price * |size|; None when unmeasurable."""
    fill = _num(row.get("fill_px"))
    stop = _num(row.get("stop_loss_px"))
    size = _num(row.get("size"))
    if fill is None or stop is None or size is None:
        return None
    rd = abs(fill - stop) * abs(size)
    return rd if rd > 0 else None


def gross_R(row: dict) -> float | None:
    """Realized GROSS P&L in R units = gross_pnl_usd / risk_usd; None when unmeasurable.

    hl_fills.gross_pnl_usd is gross of fees (the journal's realized_R is also gross —
    do not double count). Divide by the initial $ risk to land in R-space."""
    ru = risk_usd(row)
    g = _num(row.get("gross_pnl_usd"))
    if ru is None or g is None:
        return None
    return g / ru


def fee_R(row: dict, round_trip_bps: float) -> float | None:
    """Round-trip fee expressed in R = round_trip_bps / stop_bps; None when unmeasurable.

    A cost of ``round_trip_bps`` of price costs that many bps; dividing by the stop
    distance in bps converts the fee to R. Independent of size — the pure RR
    arithmetic at the heart of the fee-drag diagnosis."""
    sb = stop_bps(row)
    if sb is None or sb <= 0:
        return None
    return round_trip_bps / sb


def net_R(row: dict, round_trip_bps: float) -> float | None:
    """Modeled net R at an assumed round-trip cost = gross_R - fee_R(round_trip_bps).

    A counterfactual: what the trade nets in R if round-trip cost were
    ``round_trip_bps`` (5 realized / 12 gate / 15 live-stress). None when either leg
    is unmeasurable."""
    g = gross_R(row)
    f = fee_R(row, round_trip_bps)
    if g is None or f is None:
        return None
    return g - f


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
    if scenario.min_net_r is not None:
        nr = net_R(row, scenario.round_trip_bps)
        if nr is None or nr < scenario.min_net_r:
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


# ── R-space aggregation (the red-team gap: replay grades $, the gate optimizes R) ──


@dataclass(frozen=True)
class RSummary:
    """Kept-set R-space view at one assumed round-trip cost, beside the $ truth."""

    n: int
    net_usd: float
    mean_gross_R: float | None
    mean_fee_R: float | None
    mean_net_R: float | None


def _mean(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) / len(present) if present else None


def summarize_r(rows: list[dict], round_trip_bps: float) -> RSummary:
    """Aggregate the kept set in R-space at ``round_trip_bps`` alongside net $.

    net_usd reuses the realized hl_fills $ (unchanged from ``summarize``); the R
    columns are the mean per-row gross_R / fee_R / net_R so $ and R sit side by side."""
    return RSummary(
        n=len(rows),
        net_usd=sum(_num(r.get("net_pnl_usd")) or 0.0 for r in rows),
        mean_gross_R=_mean([gross_R(r) for r in rows]),
        mean_fee_R=_mean([fee_R(r, round_trip_bps) for r in rows]),
        mean_net_R=_mean([net_R(r, round_trip_bps) for r in rows]),
    )


# Planned reward:risk buckets — re-confirms the "gross +<1.25R, -≥1.5R" payoff
# signature (winners small, losers big) by where each trade's planned RR sat.
_RR_BUCKETS: tuple[tuple[float, float], ...] = (
    (0.0, 1.0),
    (1.0, 1.25),
    (1.25, 1.5),
    (1.5, 2.0),
    (2.0, float("inf")),
)


def _rr_bucket_label(lo: float, hi: float) -> str:
    return f"RR [{lo:.2f}, inf)" if hi == float("inf") else f"RR [{lo:.2f}, {hi:.2f})"


def by_rr_bucket(rows: list[dict], round_trip_bps: float) -> dict[str, RSummary]:
    """Group rows by planned rr_ratio bucket; R-summary per bucket (unmeasurable RR dropped)."""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        rr = rr_ratio(r)
        if rr is None:
            continue
        for lo, hi in _RR_BUCKETS:
            if lo <= rr < hi:
                groups.setdefault(_rr_bucket_label(lo, hi), []).append(r)
                break
    return {label: summarize_r(rs, round_trip_bps) for label, rs in groups.items()}


def widen_stop_row(row: dict, min_stop_bps: float = 30.0) -> dict:
    """Return a copy of ``row`` with the stop widened to at least ``min_stop_bps``.

    Models the Phase 2-3 structural wider stops: hold fill_px fixed, move stop out so
    stop_bps >= min_stop_bps (on the correct side from ``side``). A wider stop lowers
    fee_R (less fee drag per R). Does NOT re-simulate the trade outcome — that needs a
    paper soak (the replay's stated caveat). Rows without a measurable stop pass through."""
    out = dict(row)
    fill = _num(row.get("fill_px"))
    sb = stop_bps(row)
    if fill is None or fill <= 0 or sb is None or sb >= min_stop_bps:
        return out
    widened_distance = fill * min_stop_bps / _BPS
    is_long = str(row.get("side", "")).upper().startswith("L")
    out["stop_loss_px"] = fill - widened_distance if is_long else fill + widened_distance
    return out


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
    """The §4 what-if set + the shipped gate's floor + the Phase-0 net_R gates + an optional custom one.

    The net_R scenarios sweep the round-trip cost model (5 realized / 12 gate / 15
    live-stress) at the same min_net_r >= 0.5 floor — the keystone question: does an
    R-positive entry filter survive rising fee assumptions?"""
    scenarios = [
        Scenario("baseline (keep all)"),
        Scenario("TP1 >= 15 bips", min_tp1_bps=15.0),
        Scenario("TP1 >= 20 bips", min_tp1_bps=20.0),
        Scenario(f"shipped gate: TP1 >= {shipped_floor_bps:.0f} bips", min_tp1_bps=shipped_floor_bps),
        Scenario("RR >= 1.5", min_rr=1.5),
        Scenario("net_R >= 0.5 @5bps (realized)", min_net_r=0.5, round_trip_bps=5.0),
        Scenario("net_R >= 0.5 @12bps (gate)", min_net_r=0.5, round_trip_bps=12.0),
        Scenario("net_R >= 0.5 @15bps (live-stress)", min_net_r=0.5, round_trip_bps=15.0),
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


def _r(value: float | None) -> str:
    return "  n/a " if value is None else f"{value:+5.2f}"


def _fmt_r(s: RSummary, total_n: int) -> str:
    pct = (s.n / total_n * 100.0) if total_n else 0.0
    return (f"n={s.n:4d} ({pct:4.0f}%)  net=${s.net_usd:+7.2f}  "
            f"grossR={_r(s.mean_gross_R)}  feeR={_r(s.mean_fee_R)}  netR={_r(s.mean_net_R)}")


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
    print("  CAVEAT: proves fee_R/RR arithmetic + gate selectivity on REALIZED fills.")
    print("  It does NOT prove the win-rate of never-taken structural entries — that")
    print("  needs a Phase-3 paper soak. fee_R = round_trip_bps / stop_bps (tight stops")
    print("  carry huge fee drag in R); net_R is GROSS realized R minus that modeled fee.")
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
    scenarios = default_scenarios(floor, extra_tp1_bps)
    print("── GATE WHAT-IF ($ truth | R-space side-by-side) ───────────────────────────")
    for scenario in scenarios:
        kept = [r for r in rows if passes_gate(r, scenario)]
        print(f"  {scenario.name:<32s} {_fmt(summarize(kept), base_n)}")
        print(f"  {'':<32s} {_fmt_r(summarize_r(kept, scenario.round_trip_bps), base_n)}")
    print()

    print("── BY PLANNED RR BUCKET (gross +<1.25R / -≥1.5R payoff signature) ───────────")
    for label, rsumm in by_rr_bucket(rows, round_trip_bps=12.0).items():
        print(f"  {label:<32s} {_fmt_r(rsumm, base_n)}")
    print()

    print("── STOP-WIDEN WHAT-IF (stop_bps = max(actual, 30); fee drag falls) ─────────")
    widened = [widen_stop_row(r, min_stop_bps=30.0) for r in rows]
    for bps in (5.0, 12.0, 15.0):
        actual = summarize_r(rows, bps)
        wide = summarize_r(widened, bps)
        print(f"  @ {bps:>4.0f}bps  actual: feeR={_r(actual.mean_fee_R)} netR={_r(actual.mean_net_R)}"
              f"   widened: feeR={_r(wide.mean_fee_R)} netR={_r(wide.mean_net_R)}")
    print("  (what-if holds fill fixed + moves the stop out; it does NOT re-simulate the")
    print("   outcome — wider stops change fee_R/gross_R, not the realized win/loss here.)")
    print()

    print("── PHASE-1 GEOMETRY (realized fills — see header caveat) ───────────────────")
    cap = _mean([captured_bps(r) for r in rows])
    sb = _mean([stop_bps(r) for r in rows])
    sd = _mean([structural_target_distance_bps(r) for r in rows])
    print(f"  mean captured_bps:                  {_r(cap)}  (vs ~5.0 bps round-trip fee)")
    print(f"  mean stop_bps:                      {_r(sb)}  (R denominator; wider = less fee drag)")
    print(f"  mean (structural − arithmetic) tgt: {_r(sd)} bps  (negative = closer/reachable target)")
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
