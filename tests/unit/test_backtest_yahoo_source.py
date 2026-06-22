"""YahooDataSource OHLC → Candle mapping (backtest harness Phase 1, test plan #1)."""

from __future__ import annotations

import pandas as pd
import pytest

from backtest.yahoo_source import candles_from_frame
from domain.types import Timeframe

_M1_MS = 60_000


def _frame(rows: list[tuple[float, float, float, float, float]]) -> pd.DataFrame:
    index = pd.date_range("2020-01-01", periods=len(rows), freq="D")
    return pd.DataFrame(
        rows, columns=["Open", "High", "Low", "Close", "Volume"], index=index
    )


def test_maps_rows_to_ordered_candles() -> None:
    frame = _frame([(10.0, 12.0, 9.0, 11.0, 100.0), (11.0, 13.0, 10.5, 12.5, 150.0)])

    candles = candles_from_frame(frame, "BTC-USD")

    assert [c.close for c in candles] == [11.0, 12.5]
    first = candles[0]
    assert (first.open, first.high, first.low, first.volume) == (10.0, 12.0, 9.0, 100.0)
    assert first.market == "BTC-USD"
    assert first.timeframe == Timeframe.M1
    assert first.trades == 0


def test_synthetic_timestamps_are_monotonic_and_uniform() -> None:
    frame = _frame([(1.0, 1.0, 1.0, 1.0, 1.0)] * 4)

    candles = candles_from_frame(frame, "ETH-USD", base_ts_ms=1_000)

    timestamps = [c.exchange_ts for c in candles]
    assert timestamps == [1_000, 1_000 + _M1_MS, 1_000 + 2 * _M1_MS, 1_000 + 3 * _M1_MS]
    assert all(b > a for a, b in zip(timestamps, timestamps[1:]))


def test_flattens_yfinance_multiindex_columns() -> None:
    frame = _frame([(10.0, 12.0, 9.0, 11.0, 100.0)])
    frame.columns = pd.MultiIndex.from_tuples(
        [(c, "BTC-USD") for c in frame.columns]
    )

    candles = candles_from_frame(frame, "BTC-USD")

    assert len(candles) == 1
    assert candles[0].close == 11.0


def test_skips_nan_rows_but_keeps_timestamps_monotonic() -> None:
    frame = _frame(
        [
            (10.0, 12.0, 9.0, 11.0, 100.0),
            (float("nan"), float("nan"), float("nan"), float("nan"), 0.0),
            (11.0, 13.0, 10.5, 12.5, 150.0),
        ]
    )

    candles = candles_from_frame(frame, "BTC-USD")

    assert len(candles) == 2
    assert [c.exchange_ts for c in candles] == [0, _M1_MS]


def test_empty_frame_yields_no_candles() -> None:
    assert candles_from_frame(_frame([]), "BTC-USD") == []
