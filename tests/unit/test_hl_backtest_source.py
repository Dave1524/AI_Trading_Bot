"""HLCandleSource tests — Track-A A1 (`--source hl`, HL-native OHLC for the harness).

Proves the pure row→Candle mapper (synthetic uniform M1 timestamps, malformed rows
skipped), the injected venue-seam fetch with pagination + boundary de-dup, coin
normalisation, and determinism. Named ``test_hl_*`` so the ``make test-hl`` gate
collects it; the optional real-network smoke is ``@pytest.mark.hl_net`` (excluded
from the gate by ``-m "not hl_net"``).
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from backtest.hl_source import MAX_BARS, HLCandleSource, candles_from_hl_rows
from domain.types import Timeframe

_M1_MS = 60_000
_DEFAULT_BASE_TS_MS = 1_577_836_800_000  # yahoo_source spacing convention (non-zero)


def _row(t_ms: int, close: float = 100.0) -> dict:
    return {
        "t": t_ms, "T": t_ms + 86_400_000, "s": "BTC", "i": "1d",
        "o": str(close - 1.0), "h": str(close + 1.0), "l": str(close - 2.0),
        "c": str(close), "v": "3.5", "n": 42,
    }


def _epoch_ms(iso_date: str) -> int:
    return int(datetime.fromisoformat(iso_date).replace(tzinfo=timezone.utc).timestamp() * 1000)


class _FakeInfoClient:
    """Venue-seam double: returns queued pages, records every call."""

    def __init__(self, pages: list) -> None:
        self._pages = list(pages)
        self.calls: list[tuple] = []

    def get_candle_snapshot(self, symbol, interval, start_ms, end_ms):
        self.calls.append((symbol, interval, start_ms, end_ms))
        return self._pages.pop(0) if self._pages else []


# --- Pure mapper ---------------------------------------------------------------------


def test_hl_mapper_builds_ordered_m1_candles_with_synthetic_ts() -> None:
    rows = [_row(1_000_000 + i * 86_400_000, close=100.0 + i) for i in range(3)]

    candles = candles_from_hl_rows(rows, "BTC")

    assert [c.exchange_ts for c in candles] == [
        _DEFAULT_BASE_TS_MS + i * _M1_MS for i in range(3)
    ]
    assert all(c.timeframe is Timeframe.M1 for c in candles)
    assert all(c.market == "BTC" for c in candles)
    assert [c.close for c in candles] == [100.0, 101.0, 102.0]
    assert candles[0].open == 99.0 and candles[0].high == 101.0 and candles[0].low == 98.0
    assert candles[0].volume == 3.5
    assert candles[0].trades == 42
    assert candles[0].exchange_ts != 0  # truthy base epoch — v_reversal's `if not ts` guard


@pytest.mark.parametrize(
    "bad_row",
    [
        {"t": 1, "o": "1", "h": "2", "l": "0.5"},                      # missing c
        {"t": 1, "o": "abc", "h": "2", "l": "0.5", "c": "1"},          # non-numeric
        {"t": 1, "o": None, "h": "2", "l": "0.5", "c": "1"},           # None field
        {"t": 1, "o": "1", "h": float("nan"), "l": "0.5", "c": "1"},   # NaN
    ],
)
def test_hl_mapper_skips_malformed_rows_and_stays_monotonic(bad_row: dict) -> None:
    rows = [_row(1_000_000), bad_row, _row(2_000_000, close=105.0)]

    candles = candles_from_hl_rows(rows, "BTC")

    assert len(candles) == 2
    # synthetic ts advances per RETAINED bar — no gap where the bad row was
    assert [c.exchange_ts for c in candles] == [
        _DEFAULT_BASE_TS_MS, _DEFAULT_BASE_TS_MS + _M1_MS
    ]
    assert candles[1].close == 105.0


def test_hl_mapper_respects_custom_base_ts() -> None:
    candles = candles_from_hl_rows([_row(5)], "ETH", base_ts_ms=42_000)

    assert candles[0].exchange_ts == 42_000
    assert candles[0].market == "ETH"


# --- Injected fetch + pagination -------------------------------------------------------


def test_hl_source_paginates_and_dedupes_page_boundary() -> None:
    """Two 1m pages across the MAX_BARS seam: concatenated, ascending, boundary row once."""
    start_ms = _epoch_ms("2024-01-01")
    step_ms = MAX_BARS * _M1_MS
    page1 = [_row(start_ms + i * _M1_MS, close=100.0 + i) for i in range(3)]
    boundary = _row(start_ms + step_ms, close=200.0)
    page2 = [boundary, _row(start_ms + step_ms + _M1_MS, close=201.0)]
    fake = _FakeInfoClient([page1 + [boundary], page2])

    source = HLCandleSource("BTC", "2024-01-01", "2024-01-05", interval="1m", info_client=fake)
    candles = list(source.events())

    assert len(fake.calls) == 2  # 5760 min window > MAX_BARS → two pages
    assert len(candles) == 5     # boundary row de-duped
    assert [c.close for c in candles] == [100.0, 101.0, 102.0, 200.0, 201.0]
    ts = [c.exchange_ts for c in candles]
    assert ts == sorted(ts) and len(set(ts)) == len(ts)


def test_hl_source_normalises_coin_and_passes_interval() -> None:
    fake = _FakeInfoClient([[]])

    list(HLCandleSource("btc", "2024-01-01", "2024-01-02", interval="1d", info_client=fake).events())

    symbol, interval, start_ms, end_ms = fake.calls[0]
    assert symbol == "BTC"
    assert interval == "1d"
    assert start_ms == _epoch_ms("2024-01-01")
    assert end_ms <= _epoch_ms("2024-01-02")


@pytest.mark.parametrize("payload", [[], "not-a-list", None])
def test_hl_source_yields_nothing_on_empty_or_malformed_payload(payload) -> None:
    fake = _FakeInfoClient([payload])

    candles = list(
        HLCandleSource("BTC", "2024-01-01", "2024-01-02", info_client=fake).events()
    )

    assert candles == []


def test_hl_source_is_deterministic_across_runs() -> None:
    rows = [_row(_epoch_ms("2024-01-01") + i * 86_400_000, close=100.0 + i) for i in range(4)]

    def _run() -> list:
        fake = _FakeInfoClient([list(rows)])
        return list(
            HLCandleSource("BTC", "2024-01-01", "2024-01-10", info_client=fake).events()
        )

    assert _run() == _run()


def test_hl_source_drops_rows_outside_requested_window() -> None:
    start_ms = _epoch_ms("2024-01-02")
    end_ms = _epoch_ms("2024-01-03")
    rows = [_row(start_ms - 1), _row(start_ms), _row(end_ms)]  # before / in / at-exclusive-end
    fake = _FakeInfoClient([rows])

    candles = list(
        HLCandleSource("BTC", "2024-01-02", "2024-01-03", interval="1d", info_client=fake).events()
    )

    assert len(candles) == 1


# --- Optional real-network smoke (excluded from the gate) ------------------------------


@pytest.mark.hl_net
def test_hl_source_real_fetch_recent_daily_bars() -> None:
    import time

    end = datetime.fromtimestamp(time.time(), tz=timezone.utc).date().isoformat()
    start = datetime.fromtimestamp(time.time() - 5 * 86_400, tz=timezone.utc).date().isoformat()

    candles = list(HLCandleSource("BTC", start, end, interval="1d").events())

    assert candles, "expected recent BTC 1d bars from the live candleSnapshot endpoint"
    assert all(c.timeframe is Timeframe.M1 for c in candles)
    assert all(c.close > 0 for c in candles)
