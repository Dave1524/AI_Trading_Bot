"""SPEC-009 S11.1 (Story 08): walk-forward backtest of the exit rules.

Pure window/metric helpers + the in-memory exit engine + runner orchestration.
ReplayRunner is stubbed with an in-memory event list (no live data); PaperSim is
the real one. AC-05 (metric keys), AC-08 (empty -> []), AC-09 (thin -> skipped).
"""

from datetime import date, datetime, timezone

import pytest

from domain import Candle, Timeframe
from execution.paper_sim import PaperSim
from validation.walk_forward import (
    WalkForwardConfig,
    WalkForwardRunner,
    WalkForwardWindow,
    _SimTradeEngine,
    _metrics_from_trades,
    _rolling_windows,
    _slice,
    _SimTrade,
    _METRIC_KEYS,
)

_DAY3_MS = int(datetime(2025, 3, 3, tzinfo=timezone.utc).timestamp() * 1000)
_STEP_MS = 60_000


class _FakeReplay:
    """Stub ReplayRunner: emits a fixed in-memory event list, ignores date_range."""

    def __init__(self, events):
        self._events = events

    def replay(self, symbols, date_range, on_event_cb):
        for event in self._events:
            on_event_cb(event)


def _candle(ts_ms, o, h, low, c):
    return Candle(
        exchange_ts=ts_ms, market="BTC", timeframe=Timeframe.M1,
        open=o, high=h, low=low, close=c, volume=1.0, trades=1,
    )


def _cycle(start_ms, outcome):
    """Warmup(3) + breakout + outcome -> exactly one trade. atr_period=3, lookback=1."""
    warmup = [_candle(start_ms + i * _STEP_MS, 100, 101, 99, 100) for i in range(3)]
    breakout = _candle(start_ms + 3 * _STEP_MS, 101, 102, 101, 102)  # close 102 > prior high 101
    if outcome == "win":
        last = _candle(start_ms + 4 * _STEP_MS, 102, 111, 102, 110)  # target 110 hit
    else:
        last = _candle(start_ms + 4 * _STEP_MS, 102, 102, 97, 98)    # stop 98 hit
    return warmup + [breakout, last]


def _config(**overrides):
    base = dict(window_days=4, step_days=4, in_sample_frac=0.5, atr_period=3, breakout_lookback=1)
    base.update(overrides)
    return WalkForwardConfig(**base)


def _runner(events, **cfg_overrides):
    return WalkForwardRunner(_FakeReplay(events), PaperSim(), _config(**cfg_overrides))


# --- pure window / slice helpers -------------------------------------------------

def test_rolling_windows_oos_is_contiguous_after_in_sample():
    """AC: in-sample end + 1 day == out-of-sample start, for every fold."""
    cfg = WalkForwardConfig()  # 30d window, 7d step, 70/30
    windows = list(_rolling_windows((date(2025, 1, 1), date(2025, 3, 31)), cfg))
    assert len(windows) >= 3  # SPEC-009 S11.1 minimum 3 folds achievable
    for is_start, is_end, oos_start, oos_end in windows:
        assert (oos_start - is_end).days == 1
        assert oos_end >= oos_start


def test_rolling_windows_70_30_split_sizes():
    cfg = WalkForwardConfig(window_days=30, in_sample_frac=0.70)
    is_start, is_end, oos_start, oos_end = next(iter(_rolling_windows((date(2025, 1, 1), date(2025, 6, 1)), cfg)))
    assert (is_end - is_start).days + 1 == 21   # 70% of 30
    assert (oos_end - oos_start).days + 1 == 9   # remaining 30%


def test_slice_filters_by_utc_day_bounds():
    events = [_candle(_DAY3_MS, 1, 1, 1, 1)]
    assert _slice(events, date(2025, 3, 3), date(2025, 3, 4)) == events
    assert _slice(events, date(2025, 3, 1), date(2025, 3, 2)) == []


def test_metrics_from_trades_has_all_keys_and_zero_on_empty():
    empty = _metrics_from_trades([], WalkForwardConfig())
    assert set(empty) == set(_METRIC_KEYS)
    assert all(v == 0.0 for v in empty.values())


def test_metrics_net_below_gross_with_costs():
    trades = [_SimTrade(2.0, 0.01), _SimTrade(-1.0, 0.01), _SimTrade(2.0, 0.01), _SimTrade(-1.0, 0.01)]
    metrics = _metrics_from_trades(trades, WalkForwardConfig(fee_bps=10.0))
    gross = 0.5 * 2.0 - 0.5 * 1.0  # +0.5R
    assert metrics["net_ev_r"] < gross
    assert metrics["n_trades"] == 4
    assert metrics["win_rate"] == pytest.approx(0.5)


# --- exit engine -----------------------------------------------------------------

def _run_engine(candles, **exit_cfg):
    engine = _SimTradeEngine(_config(), PaperSim(), {"k_atr": 2.0, "target_r": 2.0, **exit_cfg})
    for c in candles:
        engine.on_event(c)
    return engine.trades


def test_engine_winning_cycle_yields_target_r():
    trades = _run_engine(_cycle(_DAY3_MS, "win"))
    assert len(trades) == 1
    assert trades[0].gross_r == pytest.approx(2.0)  # target_r


def test_engine_losing_cycle_yields_minus_one_r():
    trades = _run_engine(_cycle(_DAY3_MS, "loss"))
    assert len(trades) == 1
    assert trades[0].gross_r == pytest.approx(-1.0)


def test_engine_no_entry_during_atr_warmup():
    flat = [_candle(_DAY3_MS + i * _STEP_MS, 100, 101, 99, 100) for i in range(2)]
    assert _run_engine(flat) == []


# --- runner orchestration --------------------------------------------------------

def test_run_empty_data_returns_empty_list():
    """AC-08: no replay events -> [] (not an exception)."""
    assert _runner([]).run(["BTC"], (date(2025, 3, 1), date(2025, 3, 4)), {"k_atr": 2.0, "target_r": 2.0}) == []


def test_run_marks_thin_window_skipped():
    """AC-09: OOS trades < min_trades_for_gate -> skipped=True."""
    events = _cycle(_DAY3_MS, "win") + _cycle(_DAY3_MS + 10 * _STEP_MS, "win")
    windows = _runner(events, min_trades_for_gate=1000).run(
        ["BTC"], (date(2025, 3, 1), date(2025, 3, 4)), {"k_atr": 2.0, "target_r": 2.0}
    )
    assert len(windows) == 1
    assert windows[0].skipped is True


def test_run_window_not_skipped_when_trades_meet_floor():
    events = _cycle(_DAY3_MS, "win")
    windows = _runner(events, min_trades_for_gate=1).run(
        ["BTC"], (date(2025, 3, 1), date(2025, 3, 4)), {"k_atr": 2.0, "target_r": 2.0}
    )
    assert len(windows) == 1
    assert windows[0].skipped is False
    assert windows[0].out_of_sample_metrics["n_trades"] == 1


def test_run_window_metrics_have_all_keys():
    """AC-05: each window's OOS metrics carry the full key set."""
    events = _cycle(_DAY3_MS, "win")
    window = _runner(events, min_trades_for_gate=1).run(
        ["BTC"], (date(2025, 3, 1), date(2025, 3, 4)), {"k_atr": 2.0, "target_r": 2.0}
    )[0]
    assert isinstance(window, WalkForwardWindow)
    assert set(window.out_of_sample_metrics) == set(_METRIC_KEYS)
    assert set(window.in_sample_metrics) == set(_METRIC_KEYS)
