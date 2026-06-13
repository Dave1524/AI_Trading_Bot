"""M1 — condition vocabulary (FinceptTerminal ConditionDef pattern).

Pure, no-I/O predicates over a feature snapshot plus a short rolling history the
caller supplies. Ops: eq / lt / gt / crosses_above / crosses_below / between /
rising / falling, with a bars-ago offset and feature-vs-feature OR feature-vs-
constant comparison. Rich enough to express the DoopieCash APA confirmations —
demonstrated by the V-Reversal ">=3 candles in the impulse direction" test at the end.

History convention: a list of prior snapshots, OLDEST-FIRST, most-recent-last;
bars_ago=0 is the live snapshot, bars_ago=1 is history[-1], etc.
"""

from __future__ import annotations

import pytest

from strategy.conditions import (
    Condition,
    ConditionOp,
    consecutive_in_direction,
    evaluate_all,
)


def _snap(**kv) -> dict:
    return dict(kv)


# ---------------------------------------------------------------------------
# Scalar ops — feature vs constant
# ---------------------------------------------------------------------------

def test_gt_feature_vs_constant_true():
    c = Condition(left="adx_1m", op=ConditionOp.GT, right=25.0)
    assert c.evaluate(_snap(adx_1m=30.0), []) is True


def test_gt_feature_vs_constant_false():
    c = Condition(left="adx_1m", op=ConditionOp.GT, right=25.0)
    assert c.evaluate(_snap(adx_1m=20.0), []) is False


def test_lt_op():
    c = Condition(left="adx_1m", op=ConditionOp.LT, right=20.0)
    assert c.evaluate(_snap(adx_1m=15.0), []) is True
    assert c.evaluate(_snap(adx_1m=25.0), []) is False


def test_eq_op_with_tolerance():
    c = Condition(left="ofi", op=ConditionOp.EQ, right=0.0)
    assert c.evaluate(_snap(ofi=0.0), []) is True
    assert c.evaluate(_snap(ofi=1e-12), []) is True  # within float tolerance
    assert c.evaluate(_snap(ofi=0.5), []) is False


# ---------------------------------------------------------------------------
# Feature vs feature
# ---------------------------------------------------------------------------

def test_gt_feature_vs_feature_trend_alignment():
    """APA confirmation #3 (trend alignment): EMA(9) > EMA(21) = uptrend."""
    c = Condition(left="ema9_5m", op=ConditionOp.GT, right_feature="ema21_5m")
    assert c.evaluate(_snap(ema9_5m=101.0, ema21_5m=100.0), []) is True
    assert c.evaluate(_snap(ema9_5m=99.0, ema21_5m=100.0), []) is False


# ---------------------------------------------------------------------------
# between
# ---------------------------------------------------------------------------

def test_between_inclusive_bounds():
    c = Condition(left="spread_bps", op=ConditionOp.BETWEEN, low=1.0, high=5.0)
    assert c.evaluate(_snap(spread_bps=3.0), []) is True
    assert c.evaluate(_snap(spread_bps=1.0), []) is True
    assert c.evaluate(_snap(spread_bps=5.0), []) is True
    assert c.evaluate(_snap(spread_bps=5.5), []) is False


# ---------------------------------------------------------------------------
# bars-ago offset
# ---------------------------------------------------------------------------

def test_bars_ago_reads_history():
    """bars_ago=1 reads the previous snapshot, not the live one."""
    c = Condition(left="mark_px", op=ConditionOp.GT, right=100.0, bars_ago=1)
    history = [_snap(mark_px=99.0), _snap(mark_px=101.0)]  # oldest-first
    # live snapshot mark_px=50 is ignored; bars_ago=1 → history[-1] = 101 > 100
    assert c.evaluate(_snap(mark_px=50.0), history) is True


def test_bars_ago_missing_history_is_false_not_raise():
    c = Condition(left="mark_px", op=ConditionOp.GT, right=100.0, bars_ago=5)
    assert c.evaluate(_snap(mark_px=200.0), []) is False


# ---------------------------------------------------------------------------
# crosses_above / crosses_below (current vs previous bar)
# ---------------------------------------------------------------------------

def test_crosses_above_feature_vs_feature():
    """ema9 was <= ema21 last bar and is > ema21 now → bullish cross."""
    c = Condition(left="ema9_5m", op=ConditionOp.CROSSES_ABOVE, right_feature="ema21_5m")
    history = [_snap(ema9_5m=99.0, ema21_5m=100.0)]
    assert c.evaluate(_snap(ema9_5m=101.0, ema21_5m=100.0), history) is True


def test_crosses_above_false_when_already_above_last_bar():
    c = Condition(left="ema9_5m", op=ConditionOp.CROSSES_ABOVE, right_feature="ema21_5m")
    history = [_snap(ema9_5m=101.0, ema21_5m=100.0)]  # already above
    assert c.evaluate(_snap(ema9_5m=102.0, ema21_5m=100.0), history) is False


def test_crosses_below_feature_vs_constant():
    c = Condition(left="l2_imbalance", op=ConditionOp.CROSSES_BELOW, right=0.0)
    history = [_snap(l2_imbalance=0.1)]
    assert c.evaluate(_snap(l2_imbalance=-0.1), history) is True
    history2 = [_snap(l2_imbalance=-0.2)]  # already below
    assert c.evaluate(_snap(l2_imbalance=-0.1), history2) is False


def test_crosses_requires_history_else_false():
    c = Condition(left="ema9_5m", op=ConditionOp.CROSSES_ABOVE, right_feature="ema21_5m")
    assert c.evaluate(_snap(ema9_5m=101.0, ema21_5m=100.0), []) is False


# ---------------------------------------------------------------------------
# rising / falling over N bars
# ---------------------------------------------------------------------------

def test_rising_over_window():
    """rising: value strictly increases across the last `window` steps."""
    c = Condition(left="mark_px", op=ConditionOp.RISING, window=3)
    history = [_snap(mark_px=98.0), _snap(mark_px=99.0), _snap(mark_px=100.0)]
    assert c.evaluate(_snap(mark_px=101.0), history) is True


def test_rising_false_when_not_monotonic():
    c = Condition(left="mark_px", op=ConditionOp.RISING, window=3)
    history = [_snap(mark_px=98.0), _snap(mark_px=100.0), _snap(mark_px=99.0)]
    assert c.evaluate(_snap(mark_px=101.0), history) is False


def test_falling_over_window():
    c = Condition(left="mark_px", op=ConditionOp.FALLING, window=2)
    history = [_snap(mark_px=100.0), _snap(mark_px=99.0)]
    assert c.evaluate(_snap(mark_px=98.0), history) is True


def test_rising_insufficient_history_is_false():
    c = Condition(left="mark_px", op=ConditionOp.RISING, window=4)
    assert c.evaluate(_snap(mark_px=101.0), [_snap(mark_px=100.0)]) is False


# ---------------------------------------------------------------------------
# None-safety (warmup): any missing operand → False, never raise
# ---------------------------------------------------------------------------

def test_missing_left_value_is_false():
    c = Condition(left="adx_1m", op=ConditionOp.GT, right=25.0)
    assert c.evaluate(_snap(adx_1m=None), []) is False
    assert c.evaluate(_snap(), []) is False


def test_missing_right_feature_is_false():
    c = Condition(left="ema9_5m", op=ConditionOp.GT, right_feature="ema21_5m")
    assert c.evaluate(_snap(ema9_5m=100.0, ema21_5m=None), []) is False


# ---------------------------------------------------------------------------
# evaluate_all — AND-composition helper
# ---------------------------------------------------------------------------

def test_evaluate_all_true_only_when_every_condition_holds():
    conds = [
        Condition(left="adx_1m", op=ConditionOp.GT, right=25.0),
        Condition(left="ema9_5m", op=ConditionOp.GT, right_feature="ema21_5m"),
    ]
    snap = _snap(adx_1m=30.0, ema9_5m=101.0, ema21_5m=100.0)
    assert evaluate_all(conds, snap, []) is True
    snap_fail = _snap(adx_1m=10.0, ema9_5m=101.0, ema21_5m=100.0)
    assert evaluate_all(conds, snap_fail, []) is False


def test_evaluate_all_empty_is_true():
    assert evaluate_all([], _snap(), []) is True


# ---------------------------------------------------------------------------
# APA confirmation — ">=3 candles in the impulse direction out of the V"
# (DoopieCash V-Reversal checklist #4)
# ---------------------------------------------------------------------------

def test_consecutive_in_direction_three_green_candles_long():
    """Three consecutive rising closes confirm a long impulse out of the V."""
    closes = [100.0, 101.0, 102.0, 103.0]  # 3 up-steps across 4 prints
    assert consecutive_in_direction(closes, direction="up", min_count=3) is True


def test_consecutive_in_direction_breaks_on_a_red_candle():
    closes = [100.0, 101.0, 100.5, 101.5]  # a down-step interrupts the run
    assert consecutive_in_direction(closes, direction="up", min_count=3) is False


def test_consecutive_in_direction_down_for_shorts():
    closes = [100.0, 99.0, 98.0, 97.0]
    assert consecutive_in_direction(closes, direction="down", min_count=3) is True


def test_consecutive_counts_trailing_run_only():
    """Only the most-recent run counts (the impulse OUT of the V, not earlier ones)."""
    closes = [100.0, 101.0, 102.0, 101.0, 102.0]  # last run up is only length 1
    assert consecutive_in_direction(closes, direction="up", min_count=3) is False


def test_consecutive_in_direction_insufficient_data_is_false():
    assert consecutive_in_direction([100.0], direction="up", min_count=3) is False
    assert consecutive_in_direction([], direction="up", min_count=3) is False


def test_consecutive_in_direction_skips_none_gracefully():
    closes = [None, 100.0, 101.0, 102.0, 103.0]
    assert consecutive_in_direction(closes, direction="up", min_count=3) is True
