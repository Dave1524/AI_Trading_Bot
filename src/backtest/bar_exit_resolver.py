"""Intrabar OHLC exit resolution — protective stop / take-profit on bar high/low.

Daily (and hourly) bars have wide ranges, so a close-only exit check would be
wildly optimistic. This thin, pure component resolves whether a position's stop
or take-profit was touched *inside* a bar, using the bar's high/low.

Pessimistic tie-break: when both the stop AND the target fall inside the same
bar's range, the **stop wins** — we cannot know intrabar ordering, so we assume
the adverse fill. Trail / breakeven stop adjustment and bar-count time-stops are
the backtester's job; this resolver only decides the stop-vs-target touch and
fills at the trigger price (zero slippage, mirroring ``PaperSim``).
"""

from __future__ import annotations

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
    ``runner_trail_stop`` once it moves the stop, else the default ``stop_hit``.
    """

    side: Side
    stop_px: float
    target_px: float | None = None
    stop_reason: str = STOP_HIT


@dataclass(frozen=True)
class BarExit:
    """A resolved exit: the fill price and why it fired."""

    exit_px: float
    exit_reason: str


def resolve_bar_exit(ctx: ExitContext, bar: Candle) -> BarExit | None:
    """Resolve a stop / take-profit touch within ``bar``; None if neither fired.

    LONG: stop fires when ``bar.low <= stop_px`` (fills at ``stop_px``); target
    fires when ``bar.high >= target_px`` (fills at ``target_px``). SHORT mirrors
    (stop on ``bar.high >= stop_px``, target on ``bar.low <= target_px``). When
    both are inside the bar, the stop wins (pessimistic).
    """
    stop_touched = _stop_touched(ctx.side, ctx.stop_px, bar)
    target_touched = _target_touched(ctx.side, ctx.target_px, bar)

    if stop_touched:
        return BarExit(exit_px=ctx.stop_px, exit_reason=ctx.stop_reason)
    if target_touched and ctx.target_px is not None:
        return BarExit(exit_px=ctx.target_px, exit_reason=TARGET_HIT)
    return None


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
