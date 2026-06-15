"""Condition vocabulary — declarative price-action predicates (North Star M1 §2).

A ``Condition`` is a pure, serializable predicate over a feature snapshot plus a
short rolling history of prior snapshots the caller supplies. Modelled on
FinceptTerminal's ``ConditionDef`` (Vision §12): ops eq / lt / gt /
crosses_above / crosses_below / between / rising / falling, a bars-ago offset,
and comparison of a feature against another feature OR a constant.

The vocabulary is rich enough to express the DoopieCash APA confirmations — trend
alignment (``ema9 gt ema21``), a fresh cross (``crosses_above``), and the
">=3 candles in the impulse direction" power check (``consecutive_in_direction``).

No I/O, no Redis, no agents — predicates are pure functions of their inputs and
fail-safe: any missing / warmup operand evaluates to ``False`` (never raises into
a trading path), so an incomplete snapshot simply does not fire.

History convention: a list of prior snapshots, OLDEST-FIRST (most-recent-last).
``bars_ago=0`` reads the live snapshot, ``bars_ago=1`` reads ``history[-1]``, and
so on. ``crosses_*`` compares the live value against the previous bar.
``rising`` / ``falling`` look back ``window`` steps from the live value.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

_EQ_TOLERANCE = 1e-9


class ConditionOp(str, Enum):
    """Comparison operators a Condition can apply."""

    EQ = "eq"
    LT = "lt"
    GT = "gt"
    CROSSES_ABOVE = "crosses_above"
    CROSSES_BELOW = "crosses_below"
    BETWEEN = "between"
    RISING = "rising"
    FALLING = "falling"


@dataclass(frozen=True)
class Condition:
    """One declarative predicate over a feature snapshot (+ rolling history).

    Operand slots (use the ones the op needs; the rest stay None):
        left:           feature key the predicate is about (required).
        op:             a ``ConditionOp``.
        right:          constant the feature is compared against (eq/lt/gt/crosses_*).
        right_feature:  another feature key to compare against instead of ``right``.
        low, high:      inclusive bounds for ``between``.
        window:         look-back length for ``rising`` / ``falling`` (default 2).
        bars_ago:       offset into history for the LEFT operand (0 = live snapshot).
        right_bars_ago: offset into history for the RIGHT feature operand (0 = live).
    """

    left: str
    op: ConditionOp
    right: float | None = None
    right_feature: str | None = None
    low: float | None = None
    high: float | None = None
    window: int = 2
    bars_ago: int = 0
    right_bars_ago: int = 0

    def evaluate(self, snapshot: dict, history: list[dict]) -> bool:
        """Return True when the predicate holds; False on any missing operand."""
        if self.op is ConditionOp.BETWEEN:
            return self._eval_between(snapshot, history)
        if self.op in (ConditionOp.RISING, ConditionOp.FALLING):
            return self._eval_trend(snapshot, history)
        if self.op in (ConditionOp.CROSSES_ABOVE, ConditionOp.CROSSES_BELOW):
            return self._eval_cross(snapshot, history)
        return self._eval_scalar(snapshot, history)

    # -- scalar comparisons (eq / lt / gt) ---------------------------------

    def _eval_scalar(self, snapshot: dict, history: list[dict]) -> bool:
        left = _read(snapshot, history, self.left, self.bars_ago)
        right = self._right_value(snapshot, history)
        if left is None or right is None:
            return False
        if self.op is ConditionOp.GT:
            return left > right
        if self.op is ConditionOp.LT:
            return left < right
        if self.op is ConditionOp.EQ:
            return abs(left - right) <= _EQ_TOLERANCE
        return False

    def _eval_between(self, snapshot: dict, history: list[dict]) -> bool:
        left = _read(snapshot, history, self.left, self.bars_ago)
        if left is None or self.low is None or self.high is None:
            return False
        return self.low <= left <= self.high

    # -- crosses (current bar vs previous bar) -----------------------------

    def _eval_cross(self, snapshot: dict, history: list[dict]) -> bool:
        if not history:
            return False
        prev = history[-1]
        now_left = _read(snapshot, history, self.left, 0)
        prev_left = _value(prev, self.left)
        if now_left is None or prev_left is None:
            return False
        now_right = self._right_at(snapshot, history, ref_now=True)
        prev_right = self._right_at(prev, history, ref_now=False)
        if now_right is None or prev_right is None:
            return False
        if self.op is ConditionOp.CROSSES_ABOVE:
            return prev_left <= prev_right and now_left > now_right
        return prev_left >= prev_right and now_left < now_right

    # -- rising / falling over a window ------------------------------------

    def _eval_trend(self, snapshot: dict, history: list[dict]) -> bool:
        if self.window < 1:
            return False
        series = [_value(s, self.left) for s in history] + [_value(snapshot, self.left)]
        if len(series) < self.window + 1:
            return False
        window_vals = series[-(self.window + 1):]
        if any(v is None for v in window_vals):
            return False
        if self.op is ConditionOp.RISING:
            return all(b > a for a, b in zip(window_vals, window_vals[1:]))
        return all(b < a for a, b in zip(window_vals, window_vals[1:]))

    # -- right-operand resolution ------------------------------------------

    def _right_value(self, snapshot: dict, history: list[dict]) -> float | None:
        """Resolve the RIGHT operand for a scalar op: feature (if set) or constant."""
        if self.right_feature is not None:
            return _read(snapshot, history, self.right_feature, self.right_bars_ago)
        return self.right

    def _right_at(self, snap: dict, history: list[dict], *, ref_now: bool) -> float | None:
        """Resolve the RIGHT operand for a cross: feature on the given bar, else constant."""
        if self.right_feature is None:
            return self.right
        if ref_now:
            return _read(snap, history, self.right_feature, 0)
        return _value(snap, self.right_feature)


def _read(snapshot: dict, history: list[dict], key: str, bars_ago: int) -> float | None:
    """Read ``key`` ``bars_ago`` steps back; 0 = live snapshot, N = history[-N]."""
    if bars_ago <= 0:
        return _value(snapshot, key)
    if bars_ago > len(history):
        return None
    return _value(history[-bars_ago], key)


def _value(snap: dict, key: str) -> float | None:
    v = snap.get(key)
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def evaluate_all(conditions: list[Condition], snapshot: dict, history: list[dict]) -> bool:
    """AND-compose: True only when every condition holds (empty list → True)."""
    return all(c.evaluate(snapshot, history) for c in conditions)


def trailing_run_length(values: list[float | None], *, direction: str) -> int:
    """Length of the most-recent monotonic run in ``direction`` ("up"/"down").

    ``values`` is a close series oldest-first; counts consecutive same-direction
    steps from the latest print backward, stopping at the first break. None entries
    are skipped. This is the "enough power" magnitude behind V-Reversal confirmation
    #4 — ``consecutive_in_direction`` thresholds it; the strength of the run beyond
    the minimum feeds dynamic confidence (strategy.confidence).
    """
    clean = [float(v) for v in values if v is not None]
    run = 0
    for a, b in zip(reversed(clean), reversed(clean[:-1])):
        # a = later print, b = the print before it
        step_up = a > b
        step_down = a < b
        if direction == "up" and step_up:
            run += 1
        elif direction == "down" and step_down:
            run += 1
        else:
            break
    return run


def consecutive_in_direction(
    values: list[float | None], *, direction: str, min_count: int
) -> bool:
    """Return True when the trailing run of monotonic steps is >= ``min_count``.

    DoopieCash V-Reversal confirmation #4: ">= 3 candles in the impulse direction out
    of the V" — proof of "enough power". ``values`` is a close series oldest-first;
    ``direction`` is "up" (green, longs) or "down" (red, shorts). Only the
    most-recent run of same-direction steps is counted (the impulse OUT of the V,
    not an earlier one). None entries are skipped before counting.
    """
    clean = [float(v) for v in values if v is not None]
    if len(clean) < min_count + 1:
        return False
    return trailing_run_length(values, direction=direction) >= min_count
