"""Unit tests for HL startup candle backfill.

Warms 5m/15m StreamingATR/EMA indicators from recent 1m history so they aren't
null for up to ~5h after every HL stack restart (ema20_15m needs 20 closed 15m
bars). Covers HLInfoClient.get_candle_snapshot and CandleBackfiller.fetch.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from domain import Candle, Timeframe
from features.online import OnlineFeatureEngine
from venues.hyperliquid.backfill import _DEFAULT_LOOKBACK_MIN, CandleBackfiller
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.info_client import HLInfoClient

_MIN_MS = 60_000


def _hl_config() -> HLConfig:
    return HLConfig(
        mainnet_api="https://api.hl/info",
        testnet_api="https://api.hl-test/info",
        mainnet_ws="wss://api.hl/ws",
        testnet_ws="wss://api.hl-test/ws",
        testnet=True,
        symbols=["BTC"],
    )


def _row(open_ms: int, *, close_ms: int | None = None, close: float = 100.0) -> dict:
    """A candleSnapshot row (same shape as the WS candle `data` payload)."""
    return {
        "t": open_ms,
        "T": open_ms + _MIN_MS - 1 if close_ms is None else close_ms,
        "s": "BTC",
        "i": "1m",
        "o": str(close),
        "h": str(close + 1.0),
        "l": str(close - 1.0),
        "c": str(close),
        "v": "1.0",
        "n": 5,
    }


# ---------------------------------------------------------------------------
# HLInfoClient.get_candle_snapshot
# ---------------------------------------------------------------------------


def test_get_candle_snapshot_posts_candlesnapshot_payload():
    client = HLInfoClient(_hl_config())
    resp = MagicMock()
    resp.json.return_value = [_row(1_000), _row(61_000)]
    resp.raise_for_status = MagicMock()

    with patch(
        "venues.hyperliquid.info_client.requests.post", return_value=resp
    ) as post:
        rows = client.get_candle_snapshot("BTC", "1m", 1_000, 61_000)

    assert rows == [_row(1_000), _row(61_000)]
    payload = post.call_args.kwargs["json"]
    assert payload == {
        "type": "candleSnapshot",
        "req": {
            "coin": "BTC",
            "interval": "1m",
            "startTime": 1_000,
            "endTime": 61_000,
        },
    }


def test_get_candle_snapshot_returns_empty_when_not_a_list():
    """A malformed (non-list) /info response degrades to an empty list, not a crash."""
    client = HLInfoClient(_hl_config())
    resp = MagicMock()
    resp.json.return_value = {"error": "bad coin"}
    resp.raise_for_status = MagicMock()

    with patch("venues.hyperliquid.info_client.requests.post", return_value=resp):
        rows = client.get_candle_snapshot("BTC", "1m", 0, 1_000)

    assert rows == []


# ---------------------------------------------------------------------------
# CandleBackfiller.fetch
# ---------------------------------------------------------------------------


def test_fetch_requests_lookback_window():
    info = MagicMock()
    info.get_candle_snapshot.return_value = []
    bf = CandleBackfiller(info, lookback_min=360)
    now_ms = 10_000_000

    bf.fetch("BTC", now_ms)

    info.get_candle_snapshot.assert_called_once_with(
        "BTC", "1m", now_ms - 360 * _MIN_MS, now_ms
    )


def test_fetch_returns_candles_sorted_by_open_ts():
    info = MagicMock()
    info.get_candle_snapshot.return_value = [_row(120_000), _row(0), _row(60_000)]
    bf = CandleBackfiller(info, lookback_min=360)

    candles = bf.fetch("BTC", 10_000_000)

    assert [c.exchange_ts for c in candles] == [0, 60_000, 120_000]
    assert all(isinstance(c, Candle) for c in candles)
    assert all(c.timeframe == Timeframe.M1 for c in candles)


def test_fetch_drops_in_progress_bar():
    """A row whose close time T is in the future (still forming) is excluded so the
    live WS feed owns the current minute — no duplicate 1m bar in the current bucket."""
    info = MagicMock()
    now_ms = 200_000
    info.get_candle_snapshot.return_value = [
        _row(0, close_ms=59_999),         # closed (T <= now)
        _row(60_000, close_ms=119_999),   # closed
        _row(180_000, close_ms=239_999),  # T > now → in-progress, drop
    ]
    bf = CandleBackfiller(info, lookback_min=360)

    candles = bf.fetch("BTC", now_ms)

    assert [c.exchange_ts for c in candles] == [0, 60_000]


def test_fetch_output_warms_5m_features_when_replayed(redis_ops):
    """End-to-end: replaying fetch() output through OnlineFeatureEngine yields
    non-null atr_5m / ema21_5m — the warmth a fresh restart otherwise lacks for ~105 min."""
    info = MagicMock()
    info.get_candle_snapshot.return_value = [
        _row(_MIN_MS * i, close_ms=_MIN_MS * i + _MIN_MS - 1, close=100.0 + (i % 7))
        for i in range(130)
    ]
    bf = CandleBackfiller(info, lookback_min=360)
    candles = bf.fetch("BTC", _MIN_MS * 130)

    engine = OnlineFeatureEngine(redis_ops)
    for candle in candles:
        engine.on_event(candle)

    snap = engine.get_snapshot("BTC")
    assert snap["atr_5m"] is not None
    assert snap["atr_5m"] > 0.0
    assert snap["ema21_5m"] is not None


def test_default_lookback_warms_adx_15m(redis_ops):
    """Regression (2026-06-30): adx_15m stayed None for ~1 h after every restart, silently
    stalling hl:regime:current. The regime gate's HTF trend axis is StreamingADX(14) on 15m
    bars — non-None only after ~30 closed 15m bars (2*period + 2). The old 360-min lookback
    seeded only ~24, short of the floor; the default MUST clear it so adx_15m is warm in the
    first hl:features snapshot after startup.
    """
    # The arithmetic invariant: the default lookback must seed >= the ADX warmup need.
    assert _DEFAULT_LOOKBACK_MIN // 15 >= 30, (
        f"_DEFAULT_LOOKBACK_MIN={_DEFAULT_LOOKBACK_MIN} seeds only "
        f"{_DEFAULT_LOOKBACK_MIN // 15} closed 15m bars (< 30 the 15m ADX warmup needs)"
    )

    # A full default-lookback window of contiguous closed 1m rows. Each 15m bucket trends
    # one direction and flips next bucket, so the 15m ADX accrues real directional movement
    # (DX > 0) rather than flatlining to a degenerate zero.
    px = 100.0
    rows = []
    for i in range(_DEFAULT_LOOKBACK_MIN):
        px += 1.0 if (i // 15) % 2 == 0 else -1.0
        open_ms = _MIN_MS * i
        rows.append(_row(open_ms, close_ms=open_ms + _MIN_MS - 1, close=px))
    info = MagicMock()
    info.get_candle_snapshot.return_value = rows
    bf = CandleBackfiller(info)  # default lookback — the production path

    candles = bf.fetch("BTC", _MIN_MS * _DEFAULT_LOOKBACK_MIN)

    engine = OnlineFeatureEngine(redis_ops)
    for candle in candles:
        engine.on_event(candle)

    snap = engine.get_snapshot("BTC")
    assert snap["adx_15m"] is not None
    assert snap["adx_15m"] > 0.0
