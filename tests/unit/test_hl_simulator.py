"""Unit tests for HL-PR-07: backtest simulator, reports, and walk-forward."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from backtest.reports import compute_metrics
from backtest.simulator import BacktestSimulator
from backtest.walkforward import WalkForwardRunner
from domain import Candle, L2Book, OI, Side, Timeframe


def make_candle(symbol: str, ts_ms: int, close: float) -> Candle:
    return Candle(
        exchange_ts=ts_ms,
        market=symbol,
        timeframe=Timeframe.M1,
        open=close,
        high=close + 1.0,
        low=close - 1.0,
        close=close,
        volume=100.0,
        trades=10,
    )


def make_book(
    symbol: str,
    ts_ms: int,
    *,
    asks: list[list[float]],
    bids: list[list[float]],
) -> L2Book:
    return L2Book(exchange_ts=ts_ms, market=symbol, asks=asks, bids=bids)


def make_oi(
    symbol: str,
    ts_ms: int,
    *,
    funding_rate: float,
    mark_px: float,
    oracle_px: float,
) -> OI:
    return OI(
        exchange_ts=ts_ms,
        market=symbol,
        open_interest=1_000.0,
        funding_rate=funding_rate,
        mark_px=mark_px,
        oracle_px=oracle_px,
    )


@dataclass
class ScheduledTarget:
    ts_ms: int
    target_qty: float


class ScheduledTargetStrategy:
    """Emit signed target position sizes at scheduled timestamps."""

    def __init__(self, schedule: list[ScheduledTarget]) -> None:
        self._schedule = sorted(schedule, key=lambda item: item.ts_ms)
        self._next_idx = 0

    def on_event(self, event, snapshot, position) -> float | None:
        if self._next_idx >= len(self._schedule):
            return None
        next_target = self._schedule[self._next_idx]
        if event.exchange_ts < next_target.ts_ms:
            return None
        self._next_idx += 1
        return next_target.target_qty


class RecordingStrategy:
    fit_windows: list[list[int]] = []
    run_windows: list[list[int]] = []

    def __init__(self, config: dict | None = None) -> None:
        self._run_ts: list[int] = []

    @classmethod
    def reset(cls) -> None:
        cls.fit_windows = []
        cls.run_windows = []

    def fit(self, events: list[object]) -> None:
        self.__class__.fit_windows.append([event.exchange_ts for event in events])

    def on_event(self, event, snapshot, position) -> float | None:
        self._run_ts.append(event.exchange_ts)
        return None

    def finalize(self) -> None:
        self.__class__.run_windows.append(list(self._run_ts))


def test_backtest_simulator_round_trip_applies_fee_slippage_and_funding():
    simulator = BacktestSimulator(
        {
            "initial_cash_usd": 10_000.0,
            "taker_fee_bps": 5.0,
            "maker_fee_bps": 2.0,
            "fill_latency_mock_ms": 7.0,
        }
    )
    strategy = ScheduledTargetStrategy(
        [
            ScheduledTarget(ts_ms=61_000, target_qty=1.0),
            ScheduledTarget(ts_ms=28_871_000, target_qty=0.0),
        ]
    )
    events = [
        make_book("BTC", 60_000, asks=[[100.0, 2.0]], bids=[[99.0, 2.0]]),
        make_oi("BTC", 61_000, funding_rate=0.0002, mark_px=100.0, oracle_px=100.0),
        make_oi("BTC", 28_860_000, funding_rate=0.0002, mark_px=110.0, oracle_px=110.0),
        make_book("BTC", 28_871_000, asks=[[111.0, 2.0]], bids=[[110.0, 2.0]]),
    ]

    result = simulator.run(strategy, events)

    assert list(result.trade_ledger["action"]) == ["buy", "sell"]
    assert result.trade_ledger.iloc[0]["avg_fill_px"] >= 100.0
    assert result.trade_ledger.iloc[0]["fee_usd"] == pytest.approx(0.05)
    assert result.trade_ledger.iloc[1]["fee_usd"] == pytest.approx(0.055)
    assert result.trade_ledger.iloc[1]["funding_usd"] == pytest.approx(0.022)
    assert result.trade_ledger.iloc[1]["realized_pnl_usd"] == pytest.approx(9.873)
    assert result.equity_curve.iloc[-1] == pytest.approx(10_009.873)
    assert result.exec_kpis.slippage_p50_bps > 0.0
    assert result.exec_kpis.slippage_p95_bps >= result.exec_kpis.slippage_p50_bps
    assert result.exec_kpis.reject_rate == pytest.approx(0.0)
    assert result.exec_kpis.ioc_hit_rate == pytest.approx(1.0)
    assert result.exec_kpis.fill_latency_mock_ms == pytest.approx(7.0)


def test_backtest_simulator_records_partial_fill_when_depth_is_insufficient():
    simulator = BacktestSimulator({"initial_cash_usd": 5_000.0})
    strategy = ScheduledTargetStrategy([ScheduledTarget(ts_ms=2_000, target_qty=1.0)])
    events = [
        make_book("BTC", 1_000, asks=[[100.0, 0.4]], bids=[[99.0, 1.0]]),
        make_oi("BTC", 2_000, funding_rate=0.0, mark_px=100.0, oracle_px=100.0),
    ]

    result = simulator.run(strategy, events)

    assert len(result.trade_ledger) == 1
    row = result.trade_ledger.iloc[0]
    assert row["requested_qty"] == pytest.approx(1.0)
    assert row["filled_qty"] == pytest.approx(0.4)
    assert bool(row["filled"]) is False
    assert result.exec_kpis.ioc_hit_rate == pytest.approx(0.0)


def test_compute_metrics_reports_positive_sharpe_for_profitable_sim():
    simulator = BacktestSimulator({"initial_cash_usd": 10_000.0})
    strategy = ScheduledTargetStrategy(
        [
            ScheduledTarget(ts_ms=1_000, target_qty=1.0),
            ScheduledTarget(ts_ms=29_000_000, target_qty=0.0),
        ]
    )
    events = [
        make_book("BTC", 500, asks=[[100.0, 2.0]], bids=[[99.0, 2.0]]),
        make_oi("BTC", 1_000, funding_rate=0.0, mark_px=100.0, oracle_px=100.0),
        make_book("BTC", 29_000_000, asks=[[121.0, 2.0]], bids=[[120.0, 2.0]]),
    ]

    result = simulator.run(strategy, events)
    metrics = compute_metrics(result)

    assert metrics.sharpe > 0.0
    assert metrics.win_rate == pytest.approx(1.0)
    assert metrics.expectancy > 0.0
    assert metrics.turnover > 0.0


def test_walkforward_runner_enforces_embargo_between_train_and_test_windows():
    RecordingStrategy.reset()
    day_ms = 24 * 60 * 60 * 1000
    start = 1_700_000_000_000
    events = [
        make_candle("BTC", start + (idx * day_ms), 100.0 + idx)
        for idx in range(6)
    ]

    runner = WalkForwardRunner({"initial_cash_usd": 1_000.0}, RecordingStrategy)
    results = runner.run(events, train_days=2, test_days=1, embargo_days=1)

    assert len(results) >= 1
    assert RecordingStrategy.fit_windows[0] == [events[0].exchange_ts, events[1].exchange_ts]
    assert RecordingStrategy.run_windows[0] == [events[3].exchange_ts]
