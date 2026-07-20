"""S2 net-of-fee triple-barrier labeling — RESEARCH-001 §4, §8 (Meta-Label Veto spike).

Research-only (§9): never imported by the live bot/engine. The meta-label answers the spike's
question — did this primary signal clear the 12 bps round trip *net*? ``y=1`` iff net R after
cost > 0 at the touched barrier, NOT raw TP-before-SL (which reproduces the win-rate-vs-cost
pathology). The secondary model (a later slice) learns ``P(y=1)`` from entry-time features and
vetoes the sub-cost trades.

Path resolution REUSES the harness's ``resolve_bar_exit`` — the whole
``ohlc-threshold-v1`` conservative policy, not just the stop-wins tie-break:
an adverse stop gap fills at the bar OPEN, a crossed TP earns no price
improvement, and an ambiguous bar resolves the stop (see
``src/backtest/bar_exit_resolver.py`` for the four rules). Sharing the resolver is
deliberate — a label computed under a more optimistic fill model than the
backtest would train the secondary model to keep exactly the trades the harness
then prices as losses. This module adds the net-of-fee R accounting, the vertical
barrier / censoring, and the ``[t0, t1]`` label window each row carries for CPCV
purging.

Consequence of v1 (HL PR-25 slice 4): gapped-stop paths now label MORE negatively
than they did under the pre-v1 model. That is the intended direction — the label
is supposed to describe what the trade would actually have paid.

R geometry is size-independent price space: ``r_dist = |entry - stop|`` is the R denominator,
so a clean stop is exactly ``-1.0`` R gross and the per-R cost is ``round_trip_bps/1e4 ×
entry/r_dist`` (the same framing as ``target_planner._cost_r``, but the LOCKED flat 12 bps).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from backtest.bar_exit_resolver import STOP_HIT, TARGET_HIT, ExitContext, resolve_bar_exit
from domain.events import Candle
from domain.types import Side

if TYPE_CHECKING:  # annotations only — no runtime coupling to features/regime/config
    from exits.stop_engine import StopPlan
    from exits.target_planner import TargetPlan

TIME_STOP = "time_stop"
DEFAULT_ROUND_TRIP_BPS = 12.0  # LOCKED label/gate cost: 2.5 fee + 3.5 slip per leg (§4, §8)
_BPS = 10_000.0

__all__ = [
    "DEFAULT_ROUND_TRIP_BPS",
    "STOP_HIT",
    "TARGET_HIT",
    "TIME_STOP",
    "MetaLabel",
    "TripleBarrier",
    "barriers_from_plans",
    "label_triple_barrier",
]


@dataclass(frozen=True)
class TripleBarrier:
    """The three barriers for one primary-signal entry (López de Prado triple-barrier)."""

    side: Side
    entry_px: float
    stop_px: float            # lower barrier (protective stop); R denominator = |entry - stop|
    target_px: float | None   # upper barrier (profit target); None = stop-or-time only
    max_hold_bars: int        # vertical barrier as a forward-bar count (>= 1)


@dataclass(frozen=True)
class MetaLabel:
    """The net-of-fee outcome of one simulated trade + its CPCV purge window."""

    y: int                 # 1 iff net_r > 0 (the trade clears cost), else 0
    exit_reason: str       # STOP_HIT | TARGET_HIT | TIME_STOP
    exit_px: float
    gross_r: float         # side-signed (exit - entry) / r_dist
    net_r: float           # gross_r - cost_r
    cost_r: float          # round_trip_bps/1e4 × entry/r_dist
    t0_ms: int             # entry bar exchange_ts — label window start
    t1_ms: int             # exit bar exchange_ts — label window end (purge overlap on this)
    bars_held: int         # forward bars consumed through the exit bar
    complete: bool         # False = censored (data ran out before any barrier)


def label_triple_barrier(
    barrier: TripleBarrier,
    entry_ts_ms: int,
    forward_bars: Sequence[Candle],
    *,
    round_trip_bps: float = DEFAULT_ROUND_TRIP_BPS,
) -> MetaLabel:
    """Simulate the triple barrier over ``forward_bars`` and return the net-of-fee label.

    ``forward_bars`` are the bars AFTER entry in ascending ``exchange_ts``. Each is resolved
    by ``resolve_bar_exit``; the vertical barrier fires at ``max_hold_bars``. Raises
    ``ValueError`` for a non-positive ``max_hold_bars`` or a zero stop distance.
    """
    if barrier.max_hold_bars <= 0:
        raise ValueError("max_hold_bars must be >= 1")
    r_dist = abs(barrier.entry_px - barrier.stop_px)
    if r_dist <= 0:
        raise ValueError("stop_distance (|entry - stop|) must be > 0")

    cost_r = _cost_r(barrier.entry_px, r_dist, round_trip_bps)
    exit_px, exit_reason, t1_ms, bars_held, complete = _resolve_path(barrier, entry_ts_ms, forward_bars)
    gross_r = _gross_r(barrier.side, barrier.entry_px, exit_px, r_dist)
    net_r = gross_r - cost_r
    return MetaLabel(
        y=1 if net_r > 0 else 0,
        exit_reason=exit_reason,
        exit_px=exit_px,
        gross_r=gross_r,
        net_r=net_r,
        cost_r=cost_r,
        t0_ms=entry_ts_ms,
        t1_ms=t1_ms,
        bars_held=bars_held,
        complete=complete,
    )


def barriers_from_plans(
    *,
    entry_px: float,
    side: Side,
    stop_plan: "StopPlan",
    target_plan: "TargetPlan | None",
    max_hold_bars: int,
    use_net_target: bool = True,
) -> TripleBarrier:
    """Bridge the existing ``StopPlan`` / ``TargetPlan`` into a ``TripleBarrier`` (reuse, §11).

    Reads ``stop_plan.stop_px`` and the first take-profit — ``net_target_1_px`` (the live
    target) when ``use_net_target`` else ``gross_target_1_px``. ``target_plan=None`` →
    ``target_px=None`` (stop-or-time only). Plans are duck-typed (attribute reads only) so this
    stays free of any runtime coupling to features/regime/config.
    """
    target_px: float | None = None
    if target_plan is not None:
        target_px = target_plan.net_target_1_px if use_net_target else target_plan.gross_target_1_px
    return TripleBarrier(
        side=side,
        entry_px=entry_px,
        stop_px=stop_plan.stop_px,
        target_px=target_px,
        max_hold_bars=max_hold_bars,
    )


def _resolve_path(
    barrier: TripleBarrier, entry_ts_ms: int, forward_bars: Sequence[Candle]
) -> tuple[float, str, int, int, bool]:
    """Return (exit_px, exit_reason, t1_ms, bars_held, complete) for the first barrier touched.

    A stop/target touch within the horizon wins (complete). Otherwise the vertical barrier
    fires at the close of the last examined bar — complete iff the full ``max_hold_bars`` was
    available, else censored (data exhausted). Empty input → a censored zero-return label.
    """
    if not forward_bars:
        return barrier.entry_px, TIME_STOP, entry_ts_ms, 0, False

    ctx = ExitContext(side=barrier.side, stop_px=barrier.stop_px, target_px=barrier.target_px)
    horizon = min(barrier.max_hold_bars, len(forward_bars))
    for i in range(horizon):
        bar = forward_bars[i]
        hit = resolve_bar_exit(ctx, bar)
        if hit is not None:
            return hit.exit_px, hit.exit_reason, bar.exchange_ts, i + 1, True

    last = forward_bars[horizon - 1]
    complete = len(forward_bars) >= barrier.max_hold_bars
    return last.close, TIME_STOP, last.exchange_ts, horizon, complete


def _cost_r(entry_px: float, r_dist: float, round_trip_bps: float) -> float:
    return (round_trip_bps / _BPS) * (entry_px / r_dist)


def _gross_r(side: Side, entry_px: float, exit_px: float, r_dist: float) -> float:
    side_sign = 1.0 if side == Side.LONG else -1.0
    return side_sign * (exit_px - entry_px) / r_dist
