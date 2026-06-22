"""Event-time snapshot stamping + per-bar close sampling (test plan #5, AC8)."""

from __future__ import annotations

import pytest

from backtest.pipeline_backtester import PipelineBacktester, default_backtest_config
from domain.events import Candle
from domain.types import Timeframe
from strategy.plugins.v_reversal import VReversalStrategy


def _candle(ts: int, close: float) -> Candle:
    return Candle(
        exchange_ts=ts,
        market="BTC",
        timeframe=Timeframe.M1,
        open=close,
        high=close + 1,
        low=close - 1,
        close=close,
        volume=10.0,
        trades=0,
    )


def test_snapshot_uses_event_time_not_wall_clock() -> None:
    bt = PipelineBacktester(config=default_backtest_config(), capital_usd=10_000.0)
    bt._reset("hl_v_reversal", None)
    candle = _candle(ts=1_700_000_000_123, close=42_000.0)

    bt._engine.on_event(candle)
    snapshot = bt._snapshot_for(candle)

    assert snapshot["updated_ts_ms"] == 1_700_000_000_123
    assert snapshot["mark_px"] == 42_000.0
    assert snapshot["oracle_px"] == 42_000.0


def test_v_reversal_samples_one_close_per_synthetic_bar() -> None:
    strat = VReversalStrategy({"require_microstructure_gates": False})

    # Two ticks in the SAME bar window (same bucket) → one close accumulated.
    strat._accumulate_bar_close({"updated_ts_ms": 60_000, "mark_px": 100.0})
    strat._accumulate_bar_close({"updated_ts_ms": 90_000, "mark_px": 101.0})
    assert len(strat._closes) == 1

    # A later bar window (next bucket) → a second close.
    strat._accumulate_bar_close({"updated_ts_ms": 120_000, "mark_px": 102.0})
    assert len(strat._closes) == 2
    assert list(strat._closes) == [100.0, 102.0]
