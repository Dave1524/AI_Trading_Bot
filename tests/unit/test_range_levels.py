"""Unit tests for src/features/range_levels.py.

Covers RollingRangeLevels and RangeLevels per the brief acceptance criteria.
"""

from __future__ import annotations

import pytest

from features.range_levels import (
    RANGE_MIN_BARS_DEFAULT,
    RANGE_WINDOW_BARS_DEFAULT,
    RangeLevels,
    RollingRangeLevels,
)


# ---------------------------------------------------------------------------
# RangeLevels.pct
# ---------------------------------------------------------------------------


def test_range_levels_pct_in_range():
    """price at midpoint of range → pct == 0.5."""
    rl = RangeLevels(high=200.0, low=100.0, mid=150.0, key_upper=175.0, key_lower=125.0, span_bps=666.67)
    assert rl.pct(150.0) == pytest.approx(0.5)


def test_range_levels_pct_at_low():
    rl = RangeLevels(high=200.0, low=100.0, mid=150.0, key_upper=175.0, key_lower=125.0, span_bps=666.67)
    assert rl.pct(100.0) == pytest.approx(0.0)


def test_range_levels_pct_at_high():
    rl = RangeLevels(high=200.0, low=100.0, mid=150.0, key_upper=175.0, key_lower=125.0, span_bps=666.67)
    assert rl.pct(200.0) == pytest.approx(1.0)


def test_range_levels_pct_none_when_degenerate():
    """pct returns None when high == low (degenerate span)."""
    rl = RangeLevels(high=100.0, low=100.0, mid=100.0, key_upper=100.0, key_lower=100.0, span_bps=0.0)
    assert rl.pct(100.0) is None


def test_range_levels_span_bps_math():
    """span_bps = (high - low) / mid * 10_000."""
    high, low = 110.0, 90.0
    mid = (high + low) / 2  # 100.0
    expected_span_bps = (high - low) / mid * 10_000  # 2000.0
    rl = RangeLevels(high=high, low=low, mid=mid, key_upper=(high + mid) / 2, key_lower=(mid + low) / 2, span_bps=expected_span_bps)
    assert rl.span_bps == pytest.approx(expected_span_bps)


# ---------------------------------------------------------------------------
# RollingRangeLevels — warmup
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("window_bars,min_bars", [
    (100, 10),
    (1440, 60),
    (200, 30),
])
def test_rolling_range_levels_warmup(window_bars, min_bars):
    """Returns None until min_bars prior samples exist; non-None on call min_bars+1.

    Levels are computed from the prior window, so the first non-None requires
    min_bars bars already in the deque before the current bar is appended.
    """
    rrl = RollingRangeLevels(window_bars=window_bars, min_bars=min_bars)
    for i in range(min_bars):
        result = rrl.update(high=float(100 + i), low=float(90 + i))
        assert result is None, f"Expected None at bar {i + 1} (prior count {i}), got {result}"

    # (min_bars + 1)-th update → first non-None (prior window now has min_bars bars)
    result = rrl.update(high=110.0, low=90.0)
    assert result is not None, "Expected non-None on call min_bars + 1"
    assert isinstance(result, RangeLevels)


def test_rolling_range_levels_default_constants():
    """Module constants have the documented defaults."""
    assert RANGE_WINDOW_BARS_DEFAULT == 1440
    assert RANGE_MIN_BARS_DEFAULT == 60


# ---------------------------------------------------------------------------
# RollingRangeLevels — levels correctness (AC #2, #3)
# ---------------------------------------------------------------------------


def test_rolling_range_levels_high_low_tracking():
    """high/low of returned levels == max/min of the prior window bars.

    Levels are computed from the window state before the current bar is
    appended, so min_bars+1 calls are required for the first non-None.
    """
    rrl = RollingRangeLevels(window_bars=200, min_bars=5)
    highs = [110.0, 115.0, 108.0, 120.0, 112.0]
    lows = [90.0, 85.0, 92.0, 88.0, 95.0]
    for h, l in zip(highs, lows):
        rrl.update(high=h, low=l)
    # Trigger levels from the 5-bar prior window by feeding a 6th bar
    result = rrl.update(high=100.0, low=100.0)
    assert result is not None
    assert result.high == pytest.approx(max(highs))
    assert result.low == pytest.approx(min(lows))


def test_rolling_range_levels_five_levels_math():
    """mid, key_upper, key_lower are correct quartiles; strict ordering holds (AC #3)."""
    rrl = RollingRangeLevels(window_bars=200, min_bars=5)
    # Feed exactly 5 bars with predictable range
    for _ in range(5):
        rrl.update(high=200.0, low=100.0)
    result = rrl.update(high=200.0, low=100.0)

    assert result is not None
    high, low = result.high, result.low
    mid_expected = (high + low) / 2
    key_upper_expected = (high + mid_expected) / 2
    key_lower_expected = (mid_expected + low) / 2

    assert result.mid == pytest.approx(mid_expected)
    assert result.key_upper == pytest.approx(key_upper_expected)
    assert result.key_lower == pytest.approx(key_lower_expected)

    # Strict ordering: low < key_lower < mid < key_upper < high
    assert result.low < result.key_lower
    assert result.key_lower < result.mid
    assert result.mid < result.key_upper
    assert result.key_upper < result.high


def test_rolling_range_levels_span_bps():
    """span_bps = (high - low) / mid * 10_000."""
    rrl = RollingRangeLevels(window_bars=200, min_bars=5)
    for _ in range(5):
        rrl.update(high=110.0, low=90.0)
    result = rrl.update(high=110.0, low=90.0)
    assert result is not None
    mid = (110.0 + 90.0) / 2  # 100.0
    expected = (110.0 - 90.0) / mid * 10_000  # 2000.0
    assert result.span_bps == pytest.approx(expected)


# ---------------------------------------------------------------------------
# RollingRangeLevels — window eviction (AC #2)
# ---------------------------------------------------------------------------


def test_rolling_range_levels_window_eviction():
    """A spike that scrolls out of the window no longer affects high/low.

    Levels reflect the prior window, so the spike appears in levels on the
    bar AFTER it is ingested and disappears once it scrolls out.
    """
    window = 10
    min_bars = 5
    rrl = RollingRangeLevels(window_bars=window, min_bars=min_bars)

    # Prime: feed min_bars bars so subsequent calls return levels
    for _ in range(min_bars):
        rrl.update(high=105.0, low=95.0)

    # Ingest spike — levels here still reflect the prior all-normal window
    rrl.update(high=999.0, low=1.0)

    # Next call: prior window now contains the spike → levels should show it
    result_spike_visible = rrl.update(high=105.0, low=95.0)
    assert result_spike_visible is not None
    assert result_spike_visible.high == pytest.approx(999.0)
    assert result_spike_visible.low == pytest.approx(1.0)

    # Feed enough bars to push the spike out of the window, then one more to
    # trigger levels from the post-eviction prior window
    for _ in range(window):
        rrl.update(high=105.0, low=95.0)

    result_after = rrl.update(high=105.0, low=95.0)
    assert result_after is not None
    assert result_after.high < 200.0, "Spike should have been evicted from window"
    assert result_after.low > 50.0, "Spike low should have been evicted from window"


def test_rolling_range_levels_never_raises_on_degenerate():
    """Zero span (high == low) does not raise; returns RangeLevels with span_bps=0."""
    rrl = RollingRangeLevels(window_bars=100, min_bars=5)
    for _ in range(5):
        rrl.update(high=100.0, low=100.0)
    result = rrl.update(high=100.0, low=100.0)
    assert result is not None
    assert result.span_bps == pytest.approx(0.0)
    # pct on degenerate → None
    assert result.pct(100.0) is None


def test_rolling_range_levels_range_pct_computation():
    """RangeLevels.pct with a known series gives expected ratio."""
    rrl = RollingRangeLevels(window_bars=100, min_bars=5)
    for _ in range(5):
        rrl.update(high=200.0, low=100.0)
    result = rrl.update(high=200.0, low=100.0)
    assert result is not None
    # Price at 150 = midpoint → pct == 0.5
    assert result.pct(150.0) == pytest.approx(0.5)
    # Price at 125 = lower quartile → pct == 0.25
    assert result.pct(125.0) == pytest.approx(0.25)
    # Price at 175 = upper quartile → pct == 0.75
    assert result.pct(175.0) == pytest.approx(0.75)


# ---------------------------------------------------------------------------
# RollingRangeLevels — breakout detection regression (prior-window semantics)
# ---------------------------------------------------------------------------


def test_rolling_range_levels_breakout_above_returns_pct_above_one():
    """A bar whose close exceeds the prior window high must yield range_pct > 1.0.

    Regression for the bug where the current bar was included in the window
    before computing levels, making pct always <= 1.0 and preventing breakout
    strategies from ever arming.
    """
    rrl = RollingRangeLevels(window_bars=100, min_bars=5)
    # Prime the window with a stable range: high=200, low=100 for min_bars bars
    for _ in range(5):
        rrl.update(high=200.0, low=100.0)

    # Feed a breakout bar: high=300 (above prior window high of 200)
    # Levels should reflect the prior window (high=200, low=100)
    result = rrl.update(high=300.0, low=100.0)
    assert result is not None
    assert result.high == pytest.approx(200.0), "Levels must reflect prior window, not current bar"
    # close=300 is above the prior range high=200 → pct > 1.0
    assert result.pct(300.0) is not None
    assert result.pct(300.0) > 1.0, (
        f"range_pct for a close above prior high must be > 1.0, got {result.pct(300.0)}"
    )


def test_rolling_range_levels_breakout_below_returns_pct_below_zero():
    """A bar whose close falls below the prior window low must yield range_pct < 0.0."""
    rrl = RollingRangeLevels(window_bars=100, min_bars=5)
    for _ in range(5):
        rrl.update(high=200.0, low=100.0)

    # Feed a breakdown bar: low=50 (below prior window low of 100)
    result = rrl.update(high=200.0, low=50.0)
    assert result is not None
    assert result.low == pytest.approx(100.0), "Levels must reflect prior window, not current bar"
    # close=50 is below the prior range low=100 → pct < 0.0
    assert result.pct(50.0) is not None
    assert result.pct(50.0) < 0.0, (
        f"range_pct for a close below prior low must be < 0.0, got {result.pct(50.0)}"
    )
