"""Intrabar OHLC exit resolution — the conservative ``ohlc-threshold-v1`` policy.

Daily (and hourly) bars have wide ranges, so a close-only exit check would be
wildly optimistic. This thin, pure component resolves whether a position's stop
or take-profit was touched *inside* a bar, and at what price.

An OHLC bar hides its own intrabar path. Every place that ambiguity appears,
this policy resolves it AGAINST the trade — because the error is not symmetric:
an optimistic fill INFLATES measured net edge, which is precisely how a strategy
comes to look like it clears the ~12 bps fee floor when it does not.

The four v1 rules:

  R1  **Adverse stop gap fills at the open.** A bar whose OPEN is already past a
      protective stop never traded at the stop price — it filled worse. It fills
      at ``bar.open``. (This is the rule ``ohlc-threshold-v0`` lacked: it never
      read ``bar.open``, so a bar gapping clean through a stop still filled at
      the more favourable stop price.)
  R2  **No price improvement on targets.** A crossed TP is a resting limit order:
      it fills at its stated price, never at a better open/high/low.
  R3  **Stop-first on an ambiguous bar.** A bar containing both a stop and a TP
      resolves the stop. Applied unconditionally, including when the bar opened
      beyond the TP — see ``_stop_first`` for why no carve-out is taken there.
  R4  **No later rung after a stop.** A multi-rung bar that selects the stop
      banks no ladder rung at all.

R1/R3 are reported per-exit via :class:`BarExit`'s ``gapped`` / ``ambiguous``
flags, which the backtester aggregates into the run manifest's assumption flags
(P7) so an affected run is visible rather than silently "corrected".

Trail / breakeven stop adjustment and bar-count time-stops are the backtester's
job; this resolver only decides the stop-vs-target touch and its fill price.
Slippage is charged by the caller, not folded in here (mirroring ``PaperSim``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from domain.events import Candle
from domain.types import Side

STOP_HIT = "stop_hit"
TARGET_HIT = "target_hit"


@dataclass(frozen=True)
class ExitContext:
    """The position's currently-active exit levels for one bar.

    ``stop_reason`` carries the *nature* of the active stop so the resolver can
    label the fill — the backtester sets it to ``breakeven_stop`` /
    ``ratchet_stop`` / ``runner_trail_stop`` once it moves the stop, else the
    default ``stop_hit``.
    """

    side: Side
    stop_px: float
    target_px: float | None = None
    stop_reason: str = STOP_HIT


@dataclass(frozen=True)
class BarExit:
    """A resolved exit: the fill price, why it fired, and the v1 policy flags.

    ``gapped`` — R1 fired: the bar opened past the stop, so ``exit_px`` is the
    adverse open rather than the stop price.
    ``ambiguous`` — R3 fired: this bar also contained a reachable target, and the
    stop was chosen against the trade without knowing the intrabar order.

    Both are false on a target fill: a limit fill at its own stated price
    involves no ordering assumption.
    """

    exit_px: float
    exit_reason: str
    gapped: bool = False
    ambiguous: bool = False


def resolve_bar_exit(ctx: ExitContext, bar: Candle) -> BarExit | None:
    """Resolve a stop / take-profit touch within ``bar``; None if neither fired.

    LONG: the stop fires when ``bar.low <= stop_px``, the target when
    ``bar.high >= target_px``; SHORT mirrors both. Fill prices follow R1 (stop)
    and R2 (target); a bar holding both resolves the stop per R3.
    """
    target_touched = _target_touched(ctx.side, ctx.target_px, bar)

    if _stop_touched(ctx.side, ctx.stop_px, bar):
        return _stop_first(ctx, bar, target_touched=target_touched)
    if target_touched and ctx.target_px is not None:
        return BarExit(exit_px=ctx.target_px, exit_reason=TARGET_HIT)
    return None


@dataclass(frozen=True)
class LadderBarExit:
    """Every ladder rung crossed within one bar, plus a stop close if it fired.

    ``fills`` is empty whenever ``stop_exit`` is set — R4: once the stop is
    selected, no rung banks in that bar.
    """

    fills: tuple[float, ...] = ()
    stop_exit: BarExit | None = None


def resolve_bar_ladder_exit(
    ctx: ExitContext, bar: Candle, remaining_rungs: Sequence[float]
) -> LadderBarExit:
    """Resolve a bar against a position's stop + its ordered pending TP ladder.

    Mirrors live's per-cycle order (the stop is checked BEFORE the ladder
    scale-out every cycle, ``_exit_on_stop_or_target``): a bar touching the
    CURRENT stop resolves it and closes the WHOLE position (R3/R4), at the
    adverse open if it gapped (R1). This holds equally after one or more
    tranches have already banked — a ratcheted stop gapped through on a later
    bar cannot retroactively bank the rung above it.

    Otherwise every rung in ``remaining_rungs`` whose price is touched fires, in
    order, each at its OWN price (R2 — a gap through two rungs banks both at
    their limits, not at the bar's better mark). Touch is monotonic in distance
    from entry (rungs are laddered outward), so a plain per-rung filter yields
    exactly the touched PREFIX with no need to break early.
    """
    if _stop_touched(ctx.side, ctx.stop_px, bar):
        reachable = any(_target_touched(ctx.side, rung, bar) for rung in remaining_rungs)
        return LadderBarExit(fills=(), stop_exit=_stop_first(ctx, bar, target_touched=reachable))
    fills = tuple(rung for rung in remaining_rungs if _target_touched(ctx.side, rung, bar))
    return LadderBarExit(fills=fills, stop_exit=None)


def _stop_first(ctx: ExitContext, bar: Candle, *, target_touched: bool) -> BarExit:
    """Build the stop fill for a bar the stop has touched (R1 + R3).

    R3 is applied unconditionally, including when ``bar.open`` is already beyond
    the target. The open IS the one intrabar instant whose ordering is known, so
    that case could in principle be credited as a certain TP fill — v1
    deliberately declines. The rule is one-directional by design: a carve-out
    here would be the sole place the policy grants the trade a favourable
    intrabar assumption, and R1's whole purpose is that such credits are what
    inflate measured edge.
    """
    gap_px = _adverse_gap_px(ctx.side, ctx.stop_px, bar)
    return BarExit(
        exit_px=ctx.stop_px if gap_px is None else gap_px,
        exit_reason=ctx.stop_reason,
        gapped=gap_px is not None,
        ambiguous=target_touched,
    )


def _adverse_gap_px(side: Side, stop_px: float, bar: Candle) -> float | None:
    """``bar.open`` when the bar opened strictly past ``stop_px``, else None (R1).

    Strict inequality: an open exactly AT the stop fills at the same price under
    either reading, so it is not a gap and must not inflate the P7 gap counter.
    """
    open_px = float(bar.open)
    if side == Side.LONG:
        return open_px if open_px < stop_px else None
    return open_px if open_px > stop_px else None


def _stop_touched(side: Side, stop_px: float, bar: Candle) -> bool:
    if side == Side.LONG:
        return bar.low <= stop_px
    return bar.high >= stop_px


def _target_touched(side: Side, target_px: float | None, bar: Candle) -> bool:
    if target_px is None:
        return False
    if side == Side.LONG:
        return bar.high >= target_px
    return bar.low <= target_px
