"""OHLC candle source tests — RESEARCH-001 Track-B (gates-OFF API/OHLC label source).

Proves the provider-pluggable ``OHLCCandleSource`` yields ascending 1m ``Candle`` events,
stitches paginated provider windows contiguously, and serves a second run entirely from
the on-disk cache (no re-fetch). The Binance + HL ``klines``/``candleSnapshot`` mappers are
exercised purely (canned rows, no network) and their fetch builders are checked through an
injected getter — so the whole file runs offline. Named ``test_hl_*`` for the ``make
test-hl`` ``-k`` gate.
"""

from __future__ import annotations

import json

from domain.events import Candle
from domain.types import Timeframe
from research import binance_provider, hl_candle_provider
from research.ohlc_cache import cached_fetch
from research.ohlc_source import OHLCCandleSource, parse_date_ms


# ---------------------------------------------------------------------------
# A fake provider with a tiny per-request cap — exercises pagination + cache
# ---------------------------------------------------------------------------

class _FakeProvider:
    """In-memory OHLC provider: a small ``MAX_BARS`` forces multi-window paging."""

    NAME = "fake"
    MAX_BARS = 3

    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    def interval_ms(self, interval: str) -> int:
        return 60_000

    def symbol_for(self, logical: str) -> str:
        return logical.upper()

    def fetch_page(self, symbol: str, start_ms: int, end_ms: int, interval: str) -> list[dict]:
        self.calls.append((start_ms, end_ms))
        return [
            {"t": ts, "px": 100.0 + (ts - start_ms) // 60_000}
            for ts in range(start_ms, end_ms, 60_000)
        ]

    def to_candle(self, row: dict, symbol: str, interval: str) -> Candle:
        px = float(row["px"])
        return Candle(
            exchange_ts=int(row["t"]), market=symbol, timeframe=Timeframe.M1,
            open=px, high=px, low=px, close=px, volume=1.0, trades=1,
        )


_START = "2024-01-01T00:00:00"
_END = "2024-01-01T00:05:00"  # 5 one-minute bars; MAX_BARS=3 ⇒ exactly 2 windows


def _source(provider: _FakeProvider, cache_dir) -> OHLCCandleSource:
    return OHLCCandleSource(
        provider=provider, symbol="BTC", start=_START, end=_END,
        interval="1m", cache_dir=cache_dir,
    )


# ---------------------------------------------------------------------------
# 1. Ascending candles + contiguous pagination
# ---------------------------------------------------------------------------

def test_hl_ohlc_source_yields_ascending_candles(tmp_path) -> None:
    provider = _FakeProvider()
    candles = list(_source(provider, tmp_path).events())
    ts = [c.exchange_ts for c in candles]
    assert ts == sorted(ts)
    assert len(ts) == 5  # all 5 minutes in [start, end)
    assert all(isinstance(c, Candle) and c.market == "BTC" for c in candles)


def test_hl_ohlc_source_paginates_in_windows(tmp_path) -> None:
    """MAX_BARS=3 over a 5-bar span ⇒ two provider windows, stitched contiguously."""
    provider = _FakeProvider()
    candles = list(_source(provider, tmp_path).events())
    assert len(provider.calls) == 2  # two paged requests
    start_ms = parse_date_ms(_START)
    assert [c.exchange_ts for c in candles] == [start_ms + i * 60_000 for i in range(5)]


def test_hl_ohlc_source_excludes_end_boundary(tmp_path) -> None:
    """The window is half-open: a candle at exactly ``end`` is not emitted."""
    provider = _FakeProvider()
    end_ms = parse_date_ms(_END)
    candles = list(_source(provider, tmp_path).events())
    assert all(c.exchange_ts < end_ms for c in candles)


# ---------------------------------------------------------------------------
# 2. Second run is a pure cache hit (no re-fetch)
# ---------------------------------------------------------------------------

def test_hl_ohlc_source_second_run_is_cache_hit(tmp_path) -> None:
    first = _FakeProvider()
    list(_source(first, tmp_path).events())
    assert first.calls  # the first run hit the provider

    second = _FakeProvider()
    candles = list(_source(second, tmp_path).events())
    assert second.calls == []  # served entirely from disk cache
    assert len(candles) == 5


def test_hl_cached_fetch_reads_through_then_caches(tmp_path) -> None:
    hits = {"n": 0}

    def fetch():
        hits["n"] += 1
        return [{"a": 1}, {"a": 2}]

    first = cached_fetch(tmp_path, "win_0", fetch)
    second = cached_fetch(tmp_path, "win_0", fetch)
    assert first == second == [{"a": 1}, {"a": 2}]
    assert hits["n"] == 1  # fetch ran once; the second call hit the cache
    assert (tmp_path / "win_0.json").exists()


# ---------------------------------------------------------------------------
# 3. Binance provider — pure mapper + offline fetch builder
# ---------------------------------------------------------------------------

def test_hl_binance_to_candle_maps_kline_array() -> None:
    # Binance kline: [openTime, o, h, l, c, v, closeTime, qv, nTrades, ...]
    row = [1_700_000_000_000, "100.5", "101.0", "99.5", "100.25", "12.5",
           1_700_000_059_999, "0", 7, "0", "0", "0"]
    candle = binance_provider.to_candle(row, "BTC", "1m")
    assert candle.exchange_ts == 1_700_000_000_000
    assert candle.market == "BTC" and candle.timeframe == Timeframe.M1
    assert (candle.open, candle.high, candle.low, candle.close) == (100.5, 101.0, 99.5, 100.25)
    assert candle.volume == 12.5 and candle.trades == 7


def test_hl_binance_symbol_and_interval_helpers() -> None:
    assert binance_provider.symbol_for("BTC") == "BTCUSDT"
    assert binance_provider.symbol_for("eth") == "ETHUSDT"
    assert binance_provider.symbol_for("BTCUSDT") == "BTCUSDT"  # idempotent
    assert binance_provider.interval_ms("1m") == 60_000
    assert binance_provider.MAX_BARS == 1500  # USD-M futures cap (spot is 1000)


def test_hl_binance_fetch_page_builds_request_offline() -> None:
    seen: dict[str, str] = {}

    def fake_get(url: str) -> bytes:
        seen["url"] = url
        return json.dumps([
            [1_700_000_000_000, "100", "101", "99", "100", "5",
             1_700_000_059_999, "0", 3, "0", "0", "0"]
        ]).encode()

    rows = binance_provider.fetch_page(
        "BTCUSDT", 1_700_000_000_000, 1_700_000_300_000, "1m", get=fake_get
    )
    assert rows and rows[0][0] == 1_700_000_000_000
    assert "fapi.binance.com/fapi/v1/klines" in seen["url"]  # USD-M perp endpoint
    assert "symbol=BTCUSDT" in seen["url"] and "interval=1m" in seen["url"]
    assert "startTime=1700000000000" in seen["url"] and "limit=1500" in seen["url"]


# ---------------------------------------------------------------------------
# 4. HL candleSnapshot provider — perp-native cross-check
# ---------------------------------------------------------------------------

def test_hl_candle_to_candle_maps_snapshot_row() -> None:
    row = {"t": 1_700_000_000_000, "T": 1_700_000_059_999, "s": "BTC", "i": "1m",
           "o": "100", "c": "101", "h": "102", "l": "99", "v": "5", "n": 9}
    candle = hl_candle_provider.to_candle(row, "BTC", "1m")
    assert candle.exchange_ts == 1_700_000_000_000
    assert (candle.open, candle.close, candle.high, candle.low) == (100.0, 101.0, 102.0, 99.0)
    assert candle.volume == 5.0 and candle.trades == 9


def test_hl_candle_symbol_helper_is_identity_upper() -> None:
    assert hl_candle_provider.symbol_for("btc") == "BTC"
    assert hl_candle_provider.interval_ms("1m") == 60_000


def test_hl_candle_fetch_page_posts_candle_snapshot_offline() -> None:
    seen: dict[str, object] = {}

    def fake_post(url: str, body: bytes) -> bytes:
        seen["url"] = url
        seen["body"] = json.loads(body.decode())
        return json.dumps([
            {"t": 1_700_000_000_000, "o": "100", "c": "101", "h": "102", "l": "99",
             "v": "5", "n": 4}
        ]).encode()

    rows = hl_candle_provider.fetch_page(
        "BTC", 1_700_000_000_000, 1_700_000_300_000, "1m", post=fake_post
    )
    assert rows and rows[0]["t"] == 1_700_000_000_000
    body = seen["body"]
    assert body["type"] == "candleSnapshot"
    assert body["req"]["coin"] == "BTC" and body["req"]["startTime"] == 1_700_000_000_000
