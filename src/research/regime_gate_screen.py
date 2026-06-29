"""WI1 regime-gate falsification screen — research-only (RESEARCH-001 §9; HL-PR-06 diagnosis).

Research-only: never imported by the live bot/engine (``scripts/`` counts as live under the
isolation guard, so the runnable entry lives HERE and is invoked with
``PYTHONPATH=src python -m research.regime_gate_screen`` — see ``scripts/run_regime_gate_screen.py``
for the thin shim).

The question (HL deadlock diagnosis): the live regime gate is ADX-only on **1-minute** bars
(``adx_1m > 25 → TRENDING``), which runs structurally high in a higher-timeframe range and pins
the market TRENDING → mean-reversion signals are allocator-vetoed → zero trades. This screen
*falsifies or confirms* that on historical OHLC, comparing the current gate against candidate
HTF gates (``adx_15m``, ``adx_1h``, and a Variance-Ratio variant).

Method (direction-agnostic, lookahead-free):
  - **Ground truth** — at each decision bar, a López de Prado triple-barrier: did price travel a
    target-sized leg (either direction) within the horizon (TREND) or stay boxed (RANGE)?
  - **Routing** — each gate routes a trend-follow bet in TRENDING and a fade bet in RANGE; the
    realised **net-of-fee R** (``research.labeling``, locked 12 bps) is that gate's routed return.
  - **Score** — TREND/RANGE precision AND recall (recall guards the "never says TRENDING" trap),
    plus the net-of-fee edge and its DSR-implied Sharpe (``research.deflated_sharpe``).

Parity contract: ADX is the SAME ``StreamingADX`` the live ``OnlineFeatureEngine`` uses — the
indicator is never forked.
"""

from __future__ import annotations

import argparse
import csv
import datetime as _dt
import math
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from domain.events import Candle
from domain.types import Side
from features.ta import StreamingADX, StreamingATR, StreamingEMA
from research import hl_candle_provider
from research.deflated_sharpe import (
    deflated_sharpe_ratio,
    return_moments,
    sharpe_lower_bound,
    sharpe_ratio,
)
from research.labeling import (
    DEFAULT_ROUND_TRIP_BPS,
    TARGET_HIT,
    MetaLabel,
    TripleBarrier,
    label_triple_barrier,
)
from research.ohlc_source import OHLCCandleSource
from research.variance_ratio import VR_NEUTRAL, VR_RANGE, VR_TREND, variance_ratio, vr_regime

TREND = "TREND"
RANGE = "RANGE"
NEUTRAL = "NEUTRAL"

ADX_PERIOD = 14
ADX_TREND_MIN = 25.0   # live default (adx_trend_min)
ADX_RANGE_MAX = 20.0   # live default (adx_range_max) — the dead-zone floor
_M1_MS = 60_000
_MINUTES_PER_YEAR = 525_600.0
DSR_CONF = 0.95


# ---------------------------------------------------------------------------
# Decision row (one lookahead-free entry, all features + forward outcomes)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Decision:
    """One decision bar: entry-time features + pre-computed forward net-of-fee R per side."""

    ts_ms: int
    momentum_long: bool   # ema9 > ema20 → trend-follow direction is LONG
    above_mean: bool      # close > ema20 → fade direction is SHORT
    adx_1m: float | None
    adx_15m: float | None
    adx_1h: float | None
    vr: float | None
    truth_trend: bool     # ground truth: a target-sized leg occurred within the horizon
    net_r_long: float
    net_r_short: float


# ---------------------------------------------------------------------------
# Feature plumbing (parity: same StreamingADX as the live engine)
# ---------------------------------------------------------------------------

def build_adx_series(bars: Sequence[Candle], interval_ms: int, period: int = ADX_PERIOD) -> list[tuple[int, float]]:
    """ADX over closed HTF bars → ``[(close_ts_ms, adx)]`` ascending.

    The ADX of a bar is keyed to its CLOSE time (open ``exchange_ts`` + ``interval_ms``) so an
    as-of join never reads a bar before it closed — the lookahead guard for HTF features.
    """
    adx = StreamingADX(period)
    series: list[tuple[int, float]] = []
    prev_close: float | None = None
    for bar in bars:
        value = adx.update(bar.high, bar.low, prev_close)
        prev_close = bar.close
        if value is not None:
            series.append((bar.exchange_ts + interval_ms, value))
    return series


def as_of(series: Sequence[tuple[int, float]], ts_ms: int) -> float | None:
    """Latest ``value`` whose close-ts is ``<= ts_ms`` (None before the first close)."""
    chosen: float | None = None
    for close_ts, value in series:
        if close_ts > ts_ms:
            break
        chosen = value
    return chosen


def horizon_scaled_atr(atr_1m: float, horizon: int) -> float:
    """1m ATR scaled to the horizon's expected move (~√H diffusion).

    Barriers MUST scale to the holding horizon. A 1m-ATR stop over a 60-bar horizon is a
    fraction of the realised move, so 12 bps of fees dwarf the R (the deadlock's economic
    twin: 1m moves can't clear the fee floor). Scaling by √horizon puts the target at a
    realistic multi-bar move that can.
    """
    return atr_1m * math.sqrt(horizon)


def _label(
    side: Side, entry_px: float, scaled_atr: float, entry_ts_ms: int, forward_bars: Sequence[Candle],
    *, stop_atr: float, target_atr: float, horizon: int, round_trip_bps: float,
) -> MetaLabel:
    """Net-of-fee triple-barrier label for one horizon-scaled trade (reuses ``research.labeling``)."""
    r_dist = stop_atr * scaled_atr
    if side == Side.LONG:
        stop_px, target_px = entry_px - r_dist, entry_px + target_atr * scaled_atr
    else:
        stop_px, target_px = entry_px + r_dist, entry_px - target_atr * scaled_atr
    barrier = TripleBarrier(side=side, entry_px=entry_px, stop_px=stop_px, target_px=target_px, max_hold_bars=horizon)
    return label_triple_barrier(barrier, entry_ts_ms, forward_bars, round_trip_bps=round_trip_bps)


# ---------------------------------------------------------------------------
# Decision construction
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ScreenParams:
    """Tunable screen geometry (all bar counts are 1-minute bars)."""

    horizon: int = 60
    step: int = 60
    stop_atr: float = 1.0
    target_atr: float = 2.0
    vr_q: int = 20
    vr_window: int = 200
    vr_band: float = 0.10
    round_trip_bps: float = DEFAULT_ROUND_TRIP_BPS


def build_decisions(
    m1_bars: Sequence[Candle],
    adx15_series: Sequence[tuple[int, float]],
    adx1h_series: Sequence[tuple[int, float]],
    params: ScreenParams,
) -> list[Decision]:
    """Replay 1m bars into lookahead-free ``Decision`` rows, one every ``params.step`` bars."""
    feats = _streaming_features(m1_bars)
    closes = [bar.close for bar in m1_bars]
    decisions: list[Decision] = []
    last = len(m1_bars) - params.horizon
    for i in range(0, max(0, last), params.step):
        adx1m, atr, ema9, ema20 = feats[i]
        if atr is None or atr <= 0.0 or ema9 is None or ema20 is None:
            continue
        decisions.append(_decision_at(i, m1_bars, closes, feats, adx15_series, adx1h_series, params))
    return decisions


def _decision_at(
    i: int, m1_bars: Sequence[Candle], closes: Sequence[float],
    feats: Sequence[tuple], adx15_series, adx1h_series, params: ScreenParams,
) -> Decision:
    adx1m, atr, ema9, ema20 = feats[i]
    entry_px = closes[i]
    entry_ts = m1_bars[i].exchange_ts + _M1_MS
    forward = m1_bars[i + 1 : i + 1 + params.horizon]
    window = closes[max(0, i - params.vr_window + 1) : i + 1]
    scaled_atr = horizon_scaled_atr(atr, params.horizon)
    kw = dict(stop_atr=params.stop_atr, target_atr=params.target_atr,
              horizon=params.horizon, round_trip_bps=params.round_trip_bps)
    long_label = _label(Side.LONG, entry_px, scaled_atr, entry_ts, forward, **kw)
    short_label = _label(Side.SHORT, entry_px, scaled_atr, entry_ts, forward, **kw)
    return Decision(
        ts_ms=entry_ts,
        momentum_long=ema9 > ema20,
        above_mean=entry_px > ema20,
        adx_1m=adx1m,
        adx_15m=as_of(adx15_series, entry_ts),
        adx_1h=as_of(adx1h_series, entry_ts),
        vr=variance_ratio(window, params.vr_q) if len(window) > params.vr_q + 1 else None,
        # Brief's ground truth: a clean directional leg = the triple-barrier hit its TARGET
        # (in either direction) before the stop/time barrier. Range = neither side ran.
        truth_trend=TARGET_HIT in (long_label.exit_reason, short_label.exit_reason),
        net_r_long=long_label.net_r,
        net_r_short=short_label.net_r,
    )


def _streaming_features(m1_bars: Sequence[Candle]) -> list[tuple]:
    adx = StreamingADX(ADX_PERIOD)
    atr = StreamingATR(ADX_PERIOD)
    ema9 = StreamingEMA(9)
    ema20 = StreamingEMA(20)
    out: list[tuple] = []
    prev_close: float | None = None
    for bar in m1_bars:
        a = adx.update(bar.high, bar.low, prev_close)
        t = atr.update(bar.high, bar.low, prev_close)
        e9 = ema9.update(bar.close)
        e20 = ema20.update(bar.close)
        prev_close = bar.close
        out.append((a, t, e9, e20))
    return out


# ---------------------------------------------------------------------------
# Gates (the thing under test) + routing
# ---------------------------------------------------------------------------

Gate = Callable[[Decision], str]


def adx_gate(attr: str, *, trend_min: float = ADX_TREND_MIN, neutral_min: float | None = None) -> Gate:
    """ADX threshold gate on ``decision.<attr>``. ``neutral_min`` opens an explicit dead band.

    ``adx > trend_min`` → TREND. With ``neutral_min`` set, ``neutral_min <= adx <= trend_min`` →
    NEUTRAL (no-trade band); otherwise the sub-trend region falls through to RANGE. ``None`` adx
    (warmup) → NEUTRAL.
    """
    def gate(decision: Decision) -> str:
        adx = getattr(decision, attr)
        if adx is None:
            return NEUTRAL
        if adx > trend_min:
            return TREND
        if neutral_min is not None and adx >= neutral_min:
            return NEUTRAL
        return RANGE
    return gate


def vr_gate(band: float) -> Gate:
    """Variance-ratio gate: VR > 1+band → TREND, VR < 1-band → RANGE, else NEUTRAL."""
    def gate(decision: Decision) -> str:
        return vr_regime(decision.vr, band=band)
    return gate


def routed_net_r(decision: Decision, regime: str) -> float | None:
    """Net-of-fee R the gate earns at this bar: trend-follow in TREND, fade in RANGE, else skip."""
    if regime == TREND:
        return decision.net_r_long if decision.momentum_long else decision.net_r_short
    if regime == RANGE:
        return decision.net_r_short if decision.above_mean else decision.net_r_long
    return None


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

@dataclass
class GateScore:
    """Per-gate classification + net-of-fee edge metrics (DSR/annualised filled by ``finalize``)."""

    name: str
    n_decisions: int
    n_trend_calls: int
    n_range_calls: int
    n_neutral: int
    trend_precision: float
    trend_recall: float
    range_precision: float
    range_recall: float
    n_trades: int
    win_rate: float
    mean_net_r: float
    total_net_r: float
    sharpe: float | None
    returns: list[float] = field(repr=False, default_factory=list)
    sharpe_ann: float | None = None
    dsr: float | None = None
    sharpe_lb_ann: float | None = None
    passes: bool = False

    @property
    def trend_f1(self) -> float:
        return _f1(self.trend_precision, self.trend_recall)

    @property
    def range_f1(self) -> float:
        return _f1(self.range_precision, self.range_recall)


def score_gate(name: str, gate: Gate, decisions: Sequence[Decision]) -> GateScore:
    """Confusion (precision/recall) + routed net-of-fee returns for one gate."""
    labels = [gate(d) for d in decisions]
    truth_trend_total = sum(1 for d in decisions if d.truth_trend)
    truth_range_total = len(decisions) - truth_trend_total

    trend_hit = sum(1 for d, l in zip(decisions, labels) if l == TREND and d.truth_trend)
    range_hit = sum(1 for d, l in zip(decisions, labels) if l == RANGE and not d.truth_trend)
    n_trend = sum(1 for l in labels if l == TREND)
    n_range = sum(1 for l in labels if l == RANGE)
    n_neutral = sum(1 for l in labels if l == NEUTRAL)

    returns = [r for d, l in zip(decisions, labels) if (r := routed_net_r(d, l)) is not None]
    wins = sum(1 for r in returns if r > 0.0)
    total = sum(returns)

    return GateScore(
        name=name,
        n_decisions=len(decisions),
        n_trend_calls=n_trend,
        n_range_calls=n_range,
        n_neutral=n_neutral,
        trend_precision=_ratio(trend_hit, n_trend),
        trend_recall=_ratio(trend_hit, truth_trend_total),
        range_precision=_ratio(range_hit, n_range),
        range_recall=_ratio(range_hit, truth_range_total),
        n_trades=len(returns),
        win_rate=_ratio(wins, len(returns)),
        mean_net_r=total / len(returns) if returns else 0.0,
        total_net_r=total,
        sharpe=sharpe_ratio(returns),
        returns=returns,
    )


def finalize(scores: list[GateScore], *, baseline: str, step_minutes: int) -> None:
    """Fill DSR, annualised Sharpe + 95% lower bound, and the pass/fail verdict in place.

    A gate PASSES iff its net-of-fee edge ≥ the baseline gate's AND its DSR ≥ 0.95 AND its
    annualised 95% lower-bound Sharpe > 1 (the RESEARCH-001 promotion language).
    """
    trial_sharpes = [s.sharpe for s in scores if s.sharpe is not None]
    baseline_edge = next((s.mean_net_r for s in scores if s.name == baseline), 0.0)
    for s in scores:
        moments = return_moments(s.returns)
        if s.sharpe is None or moments is None:
            continue
        _, _, skew, kurt = moments
        ann = _annualisation_factor(s, step_minutes)
        s.sharpe_ann = s.sharpe * ann
        s.dsr = deflated_sharpe_ratio(s.sharpe, s.n_trades, skew, kurt, trial_sharpes)
        s.sharpe_lb_ann = sharpe_lower_bound(s.sharpe, s.n_trades, skew, kurt, confidence=DSR_CONF) * ann
        s.passes = (
            s.mean_net_r >= baseline_edge
            and s.dsr >= DSR_CONF
            and s.sharpe_lb_ann > 1.0
        )


def _annualisation_factor(score: GateScore, step_minutes: int) -> float:
    decisions_per_year = _MINUTES_PER_YEAR / step_minutes
    take_rate = score.n_trades / score.n_decisions if score.n_decisions else 0.0
    trades_per_year = decisions_per_year * take_rate
    return trades_per_year ** 0.5


def _ratio(num: int, den: int) -> float:
    return num / den if den else 0.0


def _f1(precision: float, recall: float) -> float:
    return 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0


# ---------------------------------------------------------------------------
# Orchestration (CLI edge — fetch, run, report)
# ---------------------------------------------------------------------------

_BANNER = (
    "=" * 84 + "\n"
    "  REGIME-GATE FALSIFICATION SCREEN — research-only, HL-PR-06 (WI1).\n"
    "  Does the live adx_1m gate mislabel HTF ranges as trends? Measure before changing live.\n"
    "  Ground truth = triple-barrier; edge = net of 12 bps; acceptance = DSR Sharpe>1 @95%.\n"
    + "=" * 84
)


def default_gates() -> list[tuple[str, Gate]]:
    """The gate matrix: current baseline + the HTF / VR candidates the brief names."""
    return [
        ("adx_1m (baseline)", adx_gate("adx_1m")),
        ("adx_15m", adx_gate("adx_15m")),
        ("adx_15m+band", adx_gate("adx_15m", neutral_min=ADX_RANGE_MAX)),
        ("adx_1h", adx_gate("adx_1h")),
        ("adx_1h+band", adx_gate("adx_1h", neutral_min=ADX_RANGE_MAX)),
        ("variance_ratio", vr_gate(0.10)),
    ]


def run_screen(decisions: list[Decision], params: ScreenParams) -> list[GateScore]:
    """Score every gate over the pooled decisions and finalise the verdict."""
    scores = [score_gate(name, gate, decisions) for name, gate in default_gates()]
    finalize(scores, baseline="adx_1m (baseline)", step_minutes=params.step)
    return scores


def _fetch(provider: str, symbol: str, start: str, end: str, interval: str) -> list[Candle]:
    return list(OHLCCandleSource(provider=provider, symbol=symbol, start=start, end=end, interval=interval).events())


def _earlier(date_str: str, days: int) -> str:
    """``date_str`` shifted ``days`` earlier — gives HTF ADX a warm start before 1m decisions."""
    base = _dt.datetime.strptime(date_str[:10], "%Y-%m-%d").replace(tzinfo=_dt.timezone.utc)
    return (base - _dt.timedelta(days=days)).strftime("%Y-%m-%d")


def _build_symbol_decisions(
    provider: str, symbol: str, start: str, end: str, params: ScreenParams, htf_warmup_days: int,
) -> list[Decision]:
    htf_start = _earlier(start, htf_warmup_days)
    m1 = _fetch(provider, symbol, start, end, "1m")
    bars_15m = _fetch(provider, symbol, htf_start, end, "15m")
    bars_1h = _fetch(provider, symbol, htf_start, end, "1h")
    adx15 = build_adx_series(bars_15m, hl_candle_provider.interval_ms("15m"))
    adx1h = build_adx_series(bars_1h, hl_candle_provider.interval_ms("1h"))
    print(f"  {symbol}: m1={len(m1)} 15m={len(bars_15m)} 1h={len(bars_1h)} "
          f"adx15_pts={len(adx15)} adx1h_pts={len(adx1h)} (htf from {htf_start})")
    return build_decisions(m1, adx15, adx1h, params)


def _print_table(scores: list[GateScore]) -> None:
    header = (f"{'Gate':<20}{'TREND%calls':>12}{'tPrec':>7}{'tRec':>7}{'rPrec':>7}{'rRec':>7}"
              f"{'N':>6}{'WR':>6}{'meanR':>8}{'Shp':>7}{'ShpAnn':>8}{'DSR':>6}{'LBann':>7}{'PASS':>6}")
    print(header)
    print("-" * len(header))
    for s in scores:
        trend_pct = _ratio(s.n_trend_calls, s.n_decisions)
        print(
            f"{s.name:<20}{trend_pct:>11.1%} {s.trend_precision:>6.2f} {s.trend_recall:>6.2f} "
            f"{s.range_precision:>6.2f} {s.range_recall:>6.2f} {s.n_trades:>5d} {s.win_rate:>5.0%} "
            f"{s.mean_net_r:>+7.3f} {_fmt(s.sharpe):>6} {_fmt(s.sharpe_ann):>7} "
            f"{_fmt(s.dsr):>5} {_fmt(s.sharpe_lb_ann):>6} {'YES' if s.passes else 'no':>5}"
        )


def _fmt(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "—"


def _write_csv(scores: list[GateScore], out_dir: str) -> str:
    path = Path(out_dir)
    path.mkdir(parents=True, exist_ok=True)
    csv_path = path / "regime_gate_results.csv"
    fields = [
        "gate", "n_decisions", "n_trend_calls", "n_range_calls", "n_neutral",
        "trend_precision", "trend_recall", "trend_f1", "range_precision", "range_recall", "range_f1",
        "n_trades", "win_rate", "mean_net_r", "total_net_r",
        "sharpe", "sharpe_ann", "dsr", "sharpe_lb_ann", "passes",
    ]
    with csv_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for s in scores:
            writer.writerow({
                "gate": s.name, "n_decisions": s.n_decisions, "n_trend_calls": s.n_trend_calls,
                "n_range_calls": s.n_range_calls, "n_neutral": s.n_neutral,
                "trend_precision": round(s.trend_precision, 4), "trend_recall": round(s.trend_recall, 4),
                "trend_f1": round(s.trend_f1, 4), "range_precision": round(s.range_precision, 4),
                "range_recall": round(s.range_recall, 4), "range_f1": round(s.range_f1, 4),
                "n_trades": s.n_trades, "win_rate": round(s.win_rate, 4),
                "mean_net_r": round(s.mean_net_r, 5), "total_net_r": round(s.total_net_r, 4),
                "sharpe": _round(s.sharpe), "sharpe_ann": _round(s.sharpe_ann),
                "dsr": _round(s.dsr), "sharpe_lb_ann": _round(s.sharpe_lb_ann), "passes": s.passes,
            })
    return str(csv_path)


def _round(value: float | None) -> float | str:
    return round(value, 5) if value is not None else ""


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Regime-gate falsification screen (WI1, research-only).")
    p.add_argument("--symbols", nargs="+", default=["BTC", "ETH"])
    p.add_argument("--provider", default=hl_candle_provider.NAME, help="OHLC provider (hl-candle | binance)")
    # HL candleSnapshot retains only ~3.5 days of 1m bars; this default span is that live
    # window — which also covers the 2026-06-24→29 deadlock range that pinned TRENDING.
    p.add_argument("--start", default="2026-06-26")
    p.add_argument("--end", default="2026-06-30")
    p.add_argument("--htf-warmup-days", type=int, default=7, help="extra HTF history before --start for ADX warmup")
    p.add_argument("--horizon", type=int, default=60, help="forward bars (1m) for barriers/ground truth")
    p.add_argument("--step", type=int, default=60, help="bars between decisions (>= horizon ⇒ non-overlapping)")
    p.add_argument("--stop-atr", type=float, default=1.0)
    p.add_argument("--target-atr", type=float, default=2.0)
    p.add_argument("--vr-q", type=int, default=20)
    p.add_argument("--vr-window", type=int, default=200)
    p.add_argument("--output-dir", default="data/research/regime_gate")
    p.add_argument("--dry-run", action="store_true", help="print config and exit (no fetch)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    params = ScreenParams(
        horizon=args.horizon, step=args.step, stop_atr=args.stop_atr,
        target_atr=args.target_atr, vr_q=args.vr_q, vr_window=args.vr_window,
    )
    print(_BANNER)
    print(f"\nConfig: symbols={args.symbols} provider={args.provider} "
          f"window={args.start}→{args.end} horizon={params.horizon} step={params.step} "
          f"stop={params.stop_atr}R target={params.target_atr}R")
    if args.dry_run:
        print("\n[dry-run] exiting before fetch.")
        return 0

    decisions: list[Decision] = []
    for symbol in args.symbols:
        decisions += _build_symbol_decisions(
            args.provider, symbol, args.start, args.end, params, args.htf_warmup_days
        )
    if not decisions:
        print("\nNo decisions built (insufficient data) — widen the window.")
        return 1
    print(f"\nPooled decisions: {len(decisions)} "
          f"(ground-truth TREND rate {sum(d.truth_trend for d in decisions) / len(decisions):.1%})\n")

    scores = run_screen(decisions, params)
    _print_table(scores)
    csv_path = _write_csv(scores, args.output_dir)
    _print_verdict(scores)
    print(f"\nCSV: {csv_path}")
    return 0


def _print_verdict(scores: list[GateScore]) -> None:
    baseline = next((s for s in scores if s.name.startswith("adx_1m")), None)
    winners = [s for s in scores if s.passes and not s.name.startswith("adx_1m")]
    print("\n" + "=" * 84)
    if baseline is not None:
        print(f"Baseline adx_1m: net edge {baseline.mean_net_r:+.4f} R/trade, "
              f"TREND recall {baseline.trend_recall:.2f}, calls TREND {(_ratio(baseline.n_trend_calls, baseline.n_decisions)):.0%} of the time.")
    if winners:
        best = max(winners, key=lambda s: (s.mean_net_r, s.trend_f1))
        print(f"WI1 RESULT: corrected gate(s) clear the bar → {', '.join(s.name for s in winners)}.")
        print(f"  Recommend WI2 adopt: {best.name} (net {best.mean_net_r:+.4f} R/trade, DSR {best.dsr:.2f}).")
    else:
        print("WI1 RESULT: NO candidate clears DSR Sharpe>1 @95% AND net-edge ≥ baseline.")
        print("  Do NOT touch the live gate on this evidence — report and reconsider (Variance Ratio / Hurst / window).")
    print("=" * 84)


if __name__ == "__main__":
    sys.exit(main())
