"""Intrabar OHLC exit resolution (backtest harness Phase 1, test plan #2)."""

from __future__ import annotations

import pytest

from backtest.bar_exit_resolver import ExitContext, resolve_bar_exit
from domain.events import Candle
from domain.types import Side, Timeframe


def _bar(high: float, low: float, close: float = 0.0) -> Candle:
    return Candle(
        exchange_ts=0,
        market="BTC",
        timeframe=Timeframe.M1,
        open=(high + low) / 2,
        high=high,
        low=low,
        close=close or (high + low) / 2,
        volume=0.0,
        trades=0,
    )


def test_long_stop_fires_and_fills_at_stop() -> None:
    ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)
    exit_ = resolve_bar_exit(ctx, _bar(high=101.0, low=98.5))
    assert exit_ is not None
    assert exit_.exit_reason == "stop_hit"
    assert exit_.exit_px == 99.0


def test_long_target_fires_and_fills_at_target() -> None:
    ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)
    exit_ = resolve_bar_exit(ctx, _bar(high=110.5, low=100.0))
    assert exit_ is not None
    assert exit_.exit_reason == "target_hit"
    assert exit_.exit_px == 110.0


def test_long_stop_wins_when_both_in_bar() -> None:
    ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)
    exit_ = resolve_bar_exit(ctx, _bar(high=111.0, low=98.0))
    assert exit_ is not None
    assert exit_.exit_reason == "stop_hit"
    assert exit_.exit_px == 99.0


def test_short_stop_fires_on_high() -> None:
    ctx = ExitContext(side=Side.SHORT, stop_px=101.0, target_px=90.0)
    exit_ = resolve_bar_exit(ctx, _bar(high=101.5, low=99.0))
    assert exit_ is not None
    assert exit_.exit_reason == "stop_hit"
    assert exit_.exit_px == 101.0


def test_short_target_fires_on_low() -> None:
    ctx = ExitContext(side=Side.SHORT, stop_px=101.0, target_px=90.0)
    exit_ = resolve_bar_exit(ctx, _bar(high=100.0, low=89.5))
    assert exit_ is not None
    assert exit_.exit_reason == "target_hit"
    assert exit_.exit_px == 90.0


def test_short_stop_wins_when_both_in_bar() -> None:
    ctx = ExitContext(side=Side.SHORT, stop_px=101.0, target_px=90.0)
    exit_ = resolve_bar_exit(ctx, _bar(high=102.0, low=89.0))
    assert exit_ is not None
    assert exit_.exit_reason == "stop_hit"


def test_no_touch_returns_none() -> None:
    ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=110.0)
    assert resolve_bar_exit(ctx, _bar(high=105.0, low=100.0)) is None


def test_stop_reason_label_is_carried_through() -> None:
    ctx = ExitContext(
        side=Side.LONG, stop_px=99.0, target_px=110.0, stop_reason="runner_trail_stop"
    )
    exit_ = resolve_bar_exit(ctx, _bar(high=101.0, low=98.0))
    assert exit_ is not None
    assert exit_.exit_reason == "runner_trail_stop"


def test_no_target_only_stop_resolves() -> None:
    ctx = ExitContext(side=Side.LONG, stop_px=99.0, target_px=None)
    assert resolve_bar_exit(ctx, _bar(high=120.0, low=100.0)) is None
    exit_ = resolve_bar_exit(ctx, _bar(high=120.0, low=98.0))
    assert exit_ is not None and exit_.exit_reason == "stop_hit"
