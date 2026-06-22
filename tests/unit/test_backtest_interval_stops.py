"""Interval-aware stop floors in the backtest config (Sharpe-inflation guard).

The M1 ``min_atr_pct`` (10 bps) floor placed daily stops a fraction of the day's
move away, inflating R multiples (10–50×) and Sharpe. ``default_backtest_config``
now stamps the bar interval so the stop engine overlays an interval-appropriate
floor. These tests assert the wiring from the backtest preset through to the
floor the engine actually applies — no full run, just the guarantee.
"""

from __future__ import annotations

from backtest.pipeline_backtester import default_backtest_config
from exits.stop_engine import min_stop_distance

# A representative HTF entry; daily ATR warmup can report a near-zero value, so the
# floor — not k*ATR — governs the stop in the pathological case.
ENTRY = 30_000.0
_DAILY_MOVE_BPS = 200.0  # a 2% daily candle move


def test_daily_config_floors_stop_at_noise_band():
    cfg = default_backtest_config(bar_interval="1d")
    # 1d override widens the floor to 100 bps (vs the 10 bps M1 default).
    assert min_stop_distance(ENTRY, cfg) == ENTRY * 0.01


def test_hourly_config_floors_above_m1():
    cfg = default_backtest_config(bar_interval="1h")
    # 50 bps hourly floor binds above the 36 bps round-trip cost floor.
    assert min_stop_distance(ENTRY, cfg) == ENTRY * 0.0050


def test_daily_r_multiple_stays_sane():
    # With the 100 bps floor a 200 bps daily move yields R ~= 2, not the ~20 the
    # 10 bps M1 floor produced (the Sharpe-inflation regression).
    cfg = default_backtest_config(bar_interval="1d")
    floor = min_stop_distance(ENTRY, cfg)
    move = ENTRY * _DAILY_MOVE_BPS / 10_000.0
    assert (move / floor) <= 5.0


def test_unknown_interval_falls_back_to_m1_floor():
    # An interval with no override entry uses the flat min_atr_pct (cost floor only).
    cfg = default_backtest_config(bar_interval="15m")
    # cost floor: 3.0 × 12 bps = 36 bps; min_atr_pct default 10 bps → cost wins.
    assert min_stop_distance(ENTRY, cfg) == ENTRY * 0.0036
