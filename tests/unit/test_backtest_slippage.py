"""Cost-realism: the ``slippage_bps`` knob charges a symmetric per-leg cost.

The pipeline sim historically charged only ``taker_fee_bps`` and wrote a literal
``slippage_bps: 0.0`` to the journal — under-charging real HL round-trip cost by
~2× and flattering research Sharpe. These tests pin the new knob: it reduces net
P&L by exactly ``slippage_frac × (entry_notional + exit_notional)`` per round
trip, defaults to a byte-identical (0.0) run, and surfaces the real bps in the row.
"""

from __future__ import annotations

import pytest

from backtest.pipeline_backtester import PipelineBacktester, default_backtest_config
from domain.events import Candle
from domain.types import Timeframe

BASE_TS = 60_000
_BPS = 10_000.0


def _candle(i: int, o: float, h: float, low: float, c: float) -> Candle:
    return Candle(
        exchange_ts=BASE_TS + i * 60_000,
        market="BTC",
        timeframe=Timeframe.M1,
        open=o,
        high=h,
        low=low,
        close=c,
        volume=10.0,
        trades=0,
    )


def _v_shape_candles() -> list[Candle]:
    """Warmup uptrend, a clean V (entry), then a stop-piercing down bar (one trade)."""
    closes = [100.0 + i * 0.5 for i in range(110)]
    closes += [152.5, 150.5, 148.5]
    closes += [150.5, 152.5, 154.5]
    candles = [_candle(i, c, c + 0.4, c - 0.4, c) for i, c in enumerate(closes)]
    candles.append(_candle(len(candles), 154.5, 154.5, 140.0, 142.0))
    return candles


class _StaticSource:
    def __init__(self, candles: list[Candle]) -> None:
        self._candles = candles

    def events(self):
        return iter(self._candles)


def _config(slippage_bps: float | None = None) -> dict:
    cfg = {**default_backtest_config(), "vol_atr_percentile": 101.0}
    if slippage_bps is not None:
        cfg["slippage_bps"] = slippage_bps
    return cfg


def _run(slippage_bps: float | None = None):
    bt = PipelineBacktester(config=_config(slippage_bps), capital_usd=10_000.0)
    result = bt.run("hl_v_reversal", _StaticSource(_v_shape_candles()))
    return bt, result


def _legs(result) -> tuple[dict, dict]:
    ledger = result.trade_ledger
    return ledger.iloc[0].to_dict(), ledger.iloc[1].to_dict()


def test_default_slippage_is_back_compat_with_zero() -> None:
    """No slippage knob (preset default 0.0) leaves equity byte-identical."""
    _, baseline = _run()
    _, explicit_zero = _run(slippage_bps=0.0)
    assert list(baseline.equity_curve) == list(explicit_zero.equity_curve)


def test_slippage_reduces_net_pnl_by_both_legs() -> None:
    """Net P&L drops by exactly slippage_frac × (entry_notional + exit_notional)."""
    slippage_bps = 3.5
    _, baseline = _run(slippage_bps=0.0)
    _, charged = _run(slippage_bps=slippage_bps)

    entry, exit_ = _legs(baseline)
    size = entry["filled_qty"]
    notional = (entry["avg_fill_px"] + exit_["avg_fill_px"]) * size
    expected_drag = (slippage_bps / _BPS) * notional

    base_final = float(baseline.equity_curve.iloc[-1])
    charged_final = float(charged.equity_curve.iloc[-1])
    assert base_final - charged_final == pytest.approx(expected_drag)


def test_round_trip_drag_is_twice_per_leg_slippage() -> None:
    """Doubling per-leg bps doubles the round-trip drag (symmetric on entry+exit)."""
    _, baseline = _run(slippage_bps=0.0)
    _, single = _run(slippage_bps=2.0)
    _, double = _run(slippage_bps=4.0)

    base_final = float(baseline.equity_curve.iloc[-1])
    drag_single = base_final - float(single.equity_curve.iloc[-1])
    drag_double = base_final - float(double.equity_curve.iloc[-1])
    assert drag_double == pytest.approx(2.0 * drag_single)


def test_ledger_rows_carry_real_slippage_bps() -> None:
    """Both legs surface the configured per-leg bps, not the legacy literal 0.0."""
    _, result = _run(slippage_bps=3.5)
    entry, exit_ = _legs(result)
    assert entry["slippage_bps"] == pytest.approx(3.5)
    assert exit_["slippage_bps"] == pytest.approx(3.5)
