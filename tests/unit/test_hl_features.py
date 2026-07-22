"""Unit tests for HL-PR-06: Online Feature Engine."""

from __future__ import annotations

import json
import math
import time

import pytest

from domain.events import Candle, L2Book, OI
from domain.types import Side, Timeframe
from features.microstructure import depth_at_bps, l2_imbalance, ofi, spread_bps
from features.online import OnlineFeatureEngine
from features.registry import FEATURE_NAMES
from features.ta import StreamingADX, StreamingATR, StreamingBBands, StreamingSMA, StreamingVWAP
from market_data.candles import CandleAggregator, ClosedBar
from market_data.orderbook import OrderBook
from redis_layer.keys import hl_features, hl_features_interval
from tests.unit._helpers.hl_factories import make_candle, make_l2book


# ---------------------------------------------------------------------------
# Microstructure functions
# ---------------------------------------------------------------------------

def test_spread_bps():
    result = spread_bps(100.0, 100.1)
    # mid = 100.05, spread = 0.1/100.05 * 10_000 ≈ 9.995
    assert abs(result - (0.1 / 100.05 * 10_000)) < 0.01


def test_spread_bps_zero_bid():
    assert spread_bps(0.0, 100.0) == 0.0


@pytest.mark.parametrize(
    ("bids", "asks", "predicate"),
    [
        ([[100.0, 10.0], [99.0, 5.0]], [[101.0, 1.0], [102.0, 1.0]], lambda r: r > 0),
        ([[100.0, 1.0]], [[101.0, 10.0], [102.0, 5.0]], lambda r: r < 0),
        ([], [], lambda r: r == 0.0),
    ],
    ids=["bullish_heavy_bid", "bearish_heavy_ask", "empty"],
)
def test_l2_imbalance(bids, asks, predicate):
    assert predicate(l2_imbalance(bids, asks))


def test_ofi_bullish():
    """Bid volume increased at same price → positive OFI."""
    prev_bids = [[100.0, 5.0]]
    curr_bids = [[100.0, 8.0]]
    prev_asks = [[101.0, 5.0]]
    curr_asks = [[101.0, 5.0]]
    result = ofi(prev_bids, prev_asks, curr_bids, curr_asks)
    assert result > 0


def test_ofi_empty_snapshots():
    assert ofi([], [], [], []) == 0.0


def test_depth_at_bps():
    """All levels within 50 bps of mid should be counted."""
    mid = 100.0
    bps = 50.0  # 0.5% threshold
    # Level at 100.4 is within 0.5%, level at 100.6 is beyond
    levels = [[100.4, 5.0], [100.6, 3.0]]
    result = depth_at_bps(levels, mid, bps)
    assert result == 5.0


# ---------------------------------------------------------------------------
# ATR warmup (AC #2)
# ---------------------------------------------------------------------------

def test_atr_warmup(redis_ops):
    """ATR(14,1m) returns None until 14 complete bars; 14th bar → float > 0."""
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"

    # Feed 13 bars → ATR must still be None
    for i in range(13):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1)))
        snapshot = engine.get_snapshot(symbol)
        assert snapshot["atr_1m"] is None, f"ATR should be None after {i + 1} bars"

    # 14th bar → ATR must be a positive float
    engine.on_event(make_candle(symbol, ts_ms=60_000 * 14))
    snapshot = engine.get_snapshot(symbol)
    assert snapshot["atr_1m"] is not None, "ATR should be non-None after 14 bars"
    assert snapshot["atr_1m"] > 0.0


# ---------------------------------------------------------------------------
# EMA accuracy (AC #2)
# ---------------------------------------------------------------------------

def test_ema_values(redis_ops):
    """EMA(9) matches pre-computed expected value after 15 bars."""
    # Known price sequence
    prices = [100.0, 102.0, 101.0, 103.0, 104.0, 102.0, 105.0, 103.0,
              104.0, 106.0, 105.0, 107.0, 106.0, 108.0, 107.0]
    # Pre-computed: SMA of first 9 = 924/9, then EMA with alpha=0.2
    # After all 15 values: 317/3 ≈ 105.6667
    expected = 317.0 / 3.0

    engine = OnlineFeatureEngine(redis_ops)
    symbol = "ETH"

    for i, price in enumerate(prices):
        engine.on_event(
            make_candle(symbol, ts_ms=60_000 * (i + 1), close=price, open_=price, high=price + 2, low=price - 2)
        )

    snapshot = engine.get_snapshot(symbol)
    assert snapshot["ema9_1m"] is not None
    assert abs(snapshot["ema9_1m"] - expected) < 1e-4


# ---------------------------------------------------------------------------
# activeAssetCtx fields (AC #3)
# ---------------------------------------------------------------------------

def test_activeAssetCtx_fields(redis_ops):
    """OI event populates funding_rate, mark_px, oracle_px in snapshot."""
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"

    oi_event = OI(
        exchange_ts=int(time.time() * 1000),
        market=symbol,
        open_interest=1234.5,
        funding_rate=0.0001,
        mark_px=50000.0,
        oracle_px=49900.0,
    )
    engine.on_event(oi_event)

    snapshot = engine.get_snapshot(symbol)
    assert snapshot["funding_rate"] == pytest.approx(0.0001)
    assert snapshot["mark_px"] == pytest.approx(50000.0)
    assert snapshot["oracle_px"] == pytest.approx(49900.0)
    assert snapshot["open_interest"] == pytest.approx(1234.5)


# ---------------------------------------------------------------------------
# 5m bar close trigger (AC #1)
# ---------------------------------------------------------------------------

def test_bar_close_triggers_5m():
    """5th bar (crossing 5m boundary) emits a 5m ClosedBar."""
    agg = CandleAggregator()
    # 4 bars in bucket 0: t=60k,120k,180k,240k; 5th bar at t=300k in bucket 1
    timestamps = [60_000, 120_000, 180_000, 240_000, 300_000]
    five_m_bars_seen = []

    for i, ts in enumerate(timestamps):
        closed = agg.on_1m_close(make_candle("BTC", ts_ms=ts))
        five_m = [b for b in closed if b.timeframe == "5m"]
        five_m_bars_seen.extend(five_m)

    # Exactly one 5m bar emitted (on the 5th call)
    assert len(five_m_bars_seen) == 1
    assert five_m_bars_seen[0].bar_count == 4  # 4 bars accumulated


def test_15m_boundary():
    """15th bar (crossing 15m boundary) emits a 15m ClosedBar exactly once."""
    agg = CandleAggregator()
    # 14 bars in bucket 0: t=60k..840k; 15th bar at t=900k in bucket 900k
    timestamps = [60_000 * i for i in range(1, 16)]  # 60k, 120k, ..., 900k
    fifteen_m_bars = []

    for ts in timestamps:
        closed = agg.on_1m_close(make_candle("BTC", ts_ms=ts))
        fifteen_m_bars.extend(b for b in closed if b.timeframe == "15m")

    assert len(fifteen_m_bars) == 1
    assert fifteen_m_bars[0].bar_count == 14  # 14 bars in [0..840k] bucket


def test_adx_15m_surfaces_in_snapshot(redis_ops):
    """HL-PR-06: the 15m ADX is computed on 15m bars and surfaced into the 1m snapshot.

    The regime gate reads adx_15m (not the 1m ADX). It must be a registered feature, None
    until the 15m ADX warms (~2*period 15m bars), then a positive float.
    """
    assert "adx_15m" in FEATURE_NAMES
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"

    engine.on_event(make_candle(symbol, ts_ms=60_000))
    assert engine.get_snapshot(symbol)["adx_15m"] is None  # no 15m bar closed yet

    # ~30 closed 15m bars (460 1m candles) with directional 15m legs so ADX warms > 0.
    px = 100.0
    for i in range(2, 462):
        px += 1.0 if (i // 15) % 2 == 0 else -1.0
        engine.on_event(make_candle(symbol, ts_ms=60_000 * i, close=px, high=px + 1.5, low=px - 1.5))

    snapshot = engine.get_snapshot(symbol)
    assert snapshot["adx_15m"] is not None
    assert snapshot["adx_15m"] > 0.0


# ---------------------------------------------------------------------------
# Redis write (AC #4)
# ---------------------------------------------------------------------------

def test_redis_write(redis_ops):
    """After 14 1m bars, hl:features:BTC:latest is written with atr_1m != None."""
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"

    for i in range(14):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1)))

    key = hl_features(symbol)
    raw = redis_ops.string_get(key)
    assert raw is not None, "Redis key should be set after 14 bars"
    data = json.loads(raw)
    assert data["atr_1m"] is not None
    assert data["symbol"] == symbol


# ---------------------------------------------------------------------------
# Performance benchmark (AC #5)
# ---------------------------------------------------------------------------

def test_performance(redis_ops):
    """Engine processes Candle events without catastrophic slowdown.

    This runs inside the normal parallel CI suite, so keep the budget wide
    enough for hosted-runner noise while still catching order-of-magnitude
    regressions. Use a dedicated benchmark job for tight latency claims.
    """
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "PERF"
    n = 1000
    max_avg_ms = 10.0

    start = time.perf_counter()
    for i in range(n):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1)))
    elapsed = time.perf_counter() - start
    avg_ms = elapsed * 1000 / n

    assert avg_ms < max_avg_ms, (
        f"{n} events took {elapsed:.2f}s ({avg_ms:.2f}ms/event), "
        f"expected <{max_avg_ms:.1f}ms/event"
    )


# ---------------------------------------------------------------------------
# OrderBook
# ---------------------------------------------------------------------------

def test_orderbook_update_stores_levels():
    """update() stores bids and asks from the L2Book event."""
    book = OrderBook()
    event = make_l2book("BTC", bids=[[100.0, 5.0], [99.0, 3.0]], asks=[[101.0, 4.0]])
    book.update(event)
    assert book.bids == [[100.0, 5.0], [99.0, 3.0]]
    assert book.asks == [[101.0, 4.0]]


def test_orderbook_prev_snapshot_tracks_previous():
    """After two updates, prev_bids/prev_asks reflect the first snapshot."""
    book = OrderBook()
    event1 = make_l2book("BTC", bids=[[100.0, 5.0]], asks=[[101.0, 4.0]])
    event2 = make_l2book("BTC", bids=[[100.5, 6.0]], asks=[[101.5, 3.0]])

    book.update(event1)
    book.update(event2)

    assert book.prev_bids == [[100.0, 5.0]]
    assert book.prev_asks == [[101.0, 4.0]]
    assert book.bids == [[100.5, 6.0]]
    assert book.asks == [[101.5, 3.0]]


def test_orderbook_best_bid_ask():
    """best_bid/best_ask return first-level prices; None on empty book."""
    book = OrderBook()
    assert book.best_bid() is None
    assert book.best_ask() is None

    book.update(make_l2book("BTC", bids=[[100.0, 5.0], [99.0, 3.0]], asks=[[101.0, 4.0]]))
    assert book.best_bid() == 100.0
    assert book.best_ask() == 101.0


def test_orderbook_depth_at_pct():
    """depth_at_pct sums levels within pct% of mid on the given side."""
    # mid = (100.0 + 101.0) / 2 = 100.5
    # 0.5% threshold = 0.005 → |price - 100.5| / 100.5 <= 0.005
    # bid 100.0: 0.5/100.5 = 0.00497 ✓  |  bid 99.0: 1.5/100.5 = 0.0149 ✗
    book = OrderBook()
    book.update(make_l2book(
        "BTC",
        bids=[[100.0, 10.0], [99.0, 5.0]],
        asks=[[101.0, 8.0], [102.0, 3.0]],
    ))
    assert book.depth_at_pct(0.5, "bid") == 10.0
    assert book.depth_at_pct(0.5, "ask") == 8.0


def test_orderbook_depth_at_pct_empty_returns_zero():
    book = OrderBook()
    assert book.depth_at_pct(0.5, "bid") == 0.0


# ---------------------------------------------------------------------------
# StreamingVWAP
# ---------------------------------------------------------------------------

def test_vwap_cumulative_accuracy():
    """VWAP matches manually computed weighted average."""
    vwap = StreamingVWAP()
    # (100*10 + 200*5 + 150*5) / (10+5+5) = 2750/20 = 137.5
    vwap.update(100.0, 10.0)
    vwap.update(200.0, 5.0)
    result = vwap.update(150.0, 5.0)
    assert result == pytest.approx(137.5)


def test_vwap_zero_volume_returns_none():
    """VWAP returns None when cumulative volume is zero."""
    vwap = StreamingVWAP()
    result = vwap.update(100.0, 0.0)
    assert result is None


def test_vwap_reset_clears_state():
    """reset() zeroes accumulators so next update starts fresh."""
    vwap = StreamingVWAP()
    vwap.update(100.0, 10.0)
    vwap.reset()
    # After reset, only one data point: 200.0 with vol 5.0 → vwap = 200.0
    result = vwap.update(200.0, 5.0)
    assert result == pytest.approx(200.0)


def test_vwap_accumulates_without_reset():
    """Without reset(), VWAP is truly cumulative across all updates."""
    vwap = StreamingVWAP()
    vwap.update(50.0, 10.0)   # pv=500, vol=10
    result = vwap.update(150.0, 10.0)  # pv=2000, vol=20 → 100.0
    assert result == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# StreamingADX
# ---------------------------------------------------------------------------

def test_adx_warmup_returns_none():
    """ADX returns None for the first 29 bars (2 * period - 1 = 27 + 2 setup bars)."""
    adx = StreamingADX(period=14)
    # Phase 0: bar 1 stores prev_high/low only; bars 2-15 accumulate 14 TR values → phase 1
    # Phase 1: bars 16-29 accumulate 14 DX values → adx set but STILL returns None
    # Bar 30: phase 2, first non-None return
    for i in range(29):
        result = adx.update(high=110.0 + i * 0.1, low=90.0, prev_close=100.0 if i > 0 else None)
        assert result is None, f"ADX should be None at bar {i + 1}, got {result}"


def test_adx_returns_float_after_warmup():
    """ADX returns a float in [0, 100] after 30 bars."""
    adx = StreamingADX(period=14)
    result = None
    for i in range(30):
        # Use increasing highs to create directional movement
        result = adx.update(high=110.0 + i, low=90.0, prev_close=100.0 if i > 0 else None)
    assert result is not None
    assert isinstance(result, float)
    assert 0.0 <= result <= 100.0


def test_adx_phase_0_to_1_transition():
    """After period+1 bars, ADX transitions from phase 0 to phase 1 (still None)."""
    adx = StreamingADX(period=14)
    # Bar 1: stores reference, no accumulation
    # Bars 2-15 (14 bars): phase 0 accumulation → transition to phase 1 on bar 15
    for i in range(15):
        result = adx.update(high=110.0, low=90.0, prev_close=100.0 if i > 0 else None)
        assert result is None
    # Internal state should now be in phase 1
    assert adx._phase == 1


# ---------------------------------------------------------------------------
# StreamingBBands
# ---------------------------------------------------------------------------

def test_bbands_warmup_returns_none():
    """BBands returns None until period values have been fed (default period=20)."""
    bb = StreamingBBands(period=20)
    for i in range(19):
        result = bb.update(100.0)
        assert result is None, f"BBands should be None at value {i + 1}"


def test_bbands_returns_tuple_at_period():
    """BBands returns a (upper, middle, lower) tuple on the 20th value."""
    bb = StreamingBBands(period=20)
    result = None
    for _ in range(20):
        result = bb.update(100.0)
    assert result is not None
    upper, middle, lower = result
    # Constant prices → std=0, so all three are equal
    assert upper == pytest.approx(100.0)
    assert middle == pytest.approx(100.0)
    assert lower == pytest.approx(100.0)


def test_bbands_values_with_variance():
    """BBands upper/lower spread from middle by num_std * population_std."""
    bb = StreamingBBands(period=3, num_std=2.0)
    # Feed [10, 20, 30]: mean=20, pop_var=(100+0+100)/3=66.667, std≈8.165
    bb.update(10.0)
    bb.update(20.0)
    result = bb.update(30.0)
    assert result is not None
    upper, middle, lower = result
    expected_std = math.sqrt(200.0 / 3.0)
    assert middle == pytest.approx(20.0, abs=1e-9)
    assert upper == pytest.approx(20.0 + 2.0 * expected_std, abs=1e-9)
    assert lower == pytest.approx(20.0 - 2.0 * expected_std, abs=1e-9)
    # upper - lower = 4 * std
    assert upper - lower == pytest.approx(4.0 * expected_std, abs=1e-9)


def test_bbands_window_rolls():
    """BBands window rolls: adding a 21st value drops the first."""
    bb = StreamingBBands(period=20)
    for _ in range(20):
        bb.update(100.0)
    # 21st value = 200.0; window is now [100]*19 + [200]
    result = bb.update(200.0)
    assert result is not None
    _, middle, _ = result
    expected_mean = (100.0 * 19 + 200.0) / 20
    assert middle == pytest.approx(expected_mean, abs=1e-9)


# ---------------------------------------------------------------------------
# StreamingATR — first bar with prev_close=None
# ---------------------------------------------------------------------------

def test_atr_first_bar_no_prev_close():
    """On the first bar, prev_close=None → TR = high - low (not max with closes)."""
    atr = StreamingATR(period=1)
    # With period=1, warmup completes after 1 bar
    # TR = high - low = 110 - 90 = 20 when prev_close is None
    result = atr.update(high=110.0, low=90.0, prev_close=None)
    assert result == pytest.approx(20.0)


def test_atr_with_prev_close_uses_true_range():
    """When prev_close is provided, TR = max(H-L, |H-prev|, |L-prev|)."""
    atr = StreamingATR(period=1)
    # Bar 1: prev_close=None, TR = 10-8 = 2 → warmup done, atr=2
    atr.update(high=10.0, low=8.0, prev_close=None)
    # Bar 2: prev_close=9.0, TR = max(10-8, |10-9|, |8-9|) = max(2,1,1) = 2
    # But say high=10, low=8, prev_close=5 → max(2, 5, 3) = 5
    result = atr.update(high=10.0, low=8.0, prev_close=5.0)
    assert result == pytest.approx(5.0)


# ---------------------------------------------------------------------------
# OnlineFeatureEngine — L2Book dispatch
# ---------------------------------------------------------------------------

def test_engine_l2book_updates_microstructure(redis_ops):
    """L2Book event updates spread_bps, l2_imbalance, ofi, depth_* in snapshot."""
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"

    event = make_l2book(
        symbol,
        bids=[[100.0, 10.0], [99.0, 5.0]],
        asks=[[101.0, 8.0], [102.0, 3.0]],
    )
    engine.on_event(event)

    snapshot = engine.get_snapshot(symbol)
    assert snapshot["spread_bps"] is not None
    assert snapshot["spread_bps"] > 0.0
    assert snapshot["l2_imbalance"] is not None
    assert snapshot["ofi"] is not None
    assert snapshot["depth_bid_50bps"] is not None
    assert snapshot["depth_ask_50bps"] is not None


def test_engine_l2book_writes_redis(redis_ops):
    """L2Book events must trigger a Redis write with microstructure fields populated.

    Updated from the original test_engine_l2book_does_not_write_redis after the RC3 fix:
    _on_l2book now calls _write_snapshot() so spread/imbalance are always fresh.
    """
    import json
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"

    engine.on_event(make_l2book(symbol, bids=[[100.0, 5.0]], asks=[[101.0, 5.0]]))

    key = hl_features(symbol)
    raw = redis_ops.string_get(key)
    assert raw is not None, "L2Book event must write snapshot to Redis"
    snapshot = json.loads(raw)
    assert snapshot["spread_bps"] is not None, "spread_bps must be non-null after L2Book"
    assert snapshot["l2_imbalance"] is not None, "l2_imbalance must be non-null after L2Book"


# ---------------------------------------------------------------------------
# Snapshot schema completeness
# ---------------------------------------------------------------------------

def test_snapshot_schema_completeness(redis_ops):
    """All keys listed in FEATURE_NAMES are present in get_snapshot()."""
    engine = OnlineFeatureEngine(redis_ops)
    snapshot = engine.get_snapshot("BTC")
    for name in FEATURE_NAMES:
        assert name in snapshot, f"Missing feature key: '{name}'"


def test_feature_names_no_duplicates():
    """FEATURE_NAMES contains no duplicate entries."""
    assert len(FEATURE_NAMES) == len(set(FEATURE_NAMES))


def test_snapshot_metadata(redis_ops):
    """Snapshot always has symbol and updated_ts_ms populated."""
    engine = OnlineFeatureEngine(redis_ops)
    snapshot = engine.get_snapshot("ETH")
    assert snapshot["symbol"] == "ETH"
    assert isinstance(snapshot["updated_ts_ms"], int)
    assert snapshot["updated_ts_ms"] > 0


# ---------------------------------------------------------------------------
# CandleAggregator — simultaneous 5m and 15m boundary
# ---------------------------------------------------------------------------

def test_candle_agg_simultaneous_5m_and_15m_boundary():
    """At ts=900_000ms, both a 5m and 15m ClosedBar are emitted simultaneously."""
    agg = CandleAggregator()
    # Feed 14 bars at 60k..840k (all in bucket_15m=0)
    # then 1 bar at 900k → crosses bucket_5m (600k→900k) AND bucket_15m (0→900k)
    timestamps = [60_000 * i for i in range(1, 16)]  # 60k to 900k

    results_at_900k: list[ClosedBar] = []
    for ts in timestamps:
        closed = agg.on_1m_close(make_candle("BTC", ts_ms=ts))
        if ts == 900_000:
            results_at_900k = closed

    timeframes = {b.timeframe for b in results_at_900k}
    assert "5m" in timeframes, "5m bar must be emitted at ts=900_000"
    assert "15m" in timeframes, "15m bar must be emitted at ts=900_000"
    assert "1m" in timeframes, "1m bar always emitted"


# ---------------------------------------------------------------------------
# BUG-1 regression: get_l2_snapshot must return cached snapshot when book empty
# ---------------------------------------------------------------------------


class TestGetL2SnapshotCached:
    def test_fix_get_l2_snapshot_returns_cached_when_book_becomes_empty(self, redis_ops):
        """get_l2_snapshot must return last valid snapshot when book is cleared.

        Regression for BUG-1: OMS gate 6 rejects all fills with no_market_data
        when bar-close fires between L2Book messages and the book becomes empty
        (e.g. after reconnect gap sending an empty L2 update).
        """
        engine = OnlineFeatureEngine(redis_ops)

        # Feed a valid L2Book → book is populated
        l2 = L2Book(
            exchange_ts=1_000_000,
            market="BTC",
            bids=[[49_990.0, 1.0]],
            asks=[[50_010.0, 1.0]],
        )
        engine.on_event(l2)

        snap = engine.get_l2_snapshot("BTC")
        assert snap is not None, "snapshot should be available after L2Book event"

        # Feed an empty L2Book (simulates reconnect gap clearing the book)
        engine.on_event(L2Book(
            exchange_ts=1_001_000,
            market="BTC",
            bids=[],
            asks=[],
        ))

        # BUG: currently returns None because book.bids/asks are empty
        # FIXED: should return the last cached non-empty snapshot
        snap_cached = engine.get_l2_snapshot("BTC")
        assert snap_cached is not None, (
            "get_l2_snapshot must return cached snapshot when book is empty "
            "(fixes OMS no_market_data rejection on every bar close)"
        )
        assert snap_cached["bids"] == [[49_990.0, 1.0]]
        assert snap_cached["asks"] == [[50_010.0, 1.0]]


# ---------------------------------------------------------------------------
# Aggregation-chain diagnostic: 5m/15m features populate from a continuous 1m
# feed. Confirms the production null (atr_5m/ema21_5m/…) is pure warmup, not an
# OnlineFeatureEngine / CandleAggregator bug. (HL backfill investigation)
# ---------------------------------------------------------------------------


def _feed_minute_bars(engine: OnlineFeatureEngine, symbol: str, count: int) -> None:
    """Feed `count` distinct closed 1m bars on consecutive minute boundaries."""
    for i in range(count):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * i, close=100.0 + (i % 7)))


def test_5m_features_populate_with_continuous_1m_feed(redis_ops):
    """130 distinct 1m bars (~2.2h) span 5m buckets 0..25 → 25 closed 5m bars.

    atr_5m needs 14 closed 5m bars, ema21_5m needs 21 — both well covered. If
    these stay None, the aggregation chain has a real bug to fix before backfill.
    """
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"
    _feed_minute_bars(engine, symbol, 130)

    snap = engine.get_snapshot(symbol)
    assert snap["atr_5m"] is not None, "atr_5m must populate after 25 closed 5m bars"
    assert snap["atr_5m"] > 0.0
    assert snap["ema9_5m"] is not None
    assert snap["ema20_5m"] is not None
    assert snap["ema21_5m"] is not None, "ema21_5m must populate after 21+ 5m bars"


def test_15m_features_populate_with_continuous_1m_feed(redis_ops):
    """340 distinct 1m bars (~5.7h) span 15m buckets 0..22 → 22 closed 15m bars.

    Covers atr_15m (14), ema9/20/21_15m. ema20_15m is the slowest warmup at
    ~5h of continuous uptime — the reason restarts leave 15m fields null.
    """
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "ETH"
    _feed_minute_bars(engine, symbol, 340)

    snap = engine.get_snapshot(symbol)
    assert snap["atr_15m"] is not None, "atr_15m must populate after 22 closed 15m bars"
    assert snap["atr_15m"] > 0.0
    assert snap["ema9_15m"] is not None
    assert snap["ema20_15m"] is not None, "ema20_15m must populate after 20+ 15m bars"
    assert snap["ema21_15m"] is not None


# ---------------------------------------------------------------------------
# Closed-candle sorted set (candle API source)
# ---------------------------------------------------------------------------

def test_closed_candle_written_to_sorted_set(redis_ops):
    engine = OnlineFeatureEngine(redis_ops)
    engine.on_event(make_candle("BTC", 60_000, close=100.0))

    members = redis_ops.sorted_set_rev_range_by_rank("hl:closed_candles:BTC:1m", 0, -1)
    assert len(members) == 1
    candle = json.loads(members[0])
    assert candle["time"] == 60_000
    assert candle["close"] == 100.0


def test_in_progress_updates_keep_one_member_per_bar(redis_ops):
    """WS delivers in-progress updates for the current bar — same ts, evolving OHLCV.

    Each update must replace the previous member, never accumulate; otherwise the
    candle API returns duplicate timestamps and the chart crashes.
    """
    engine = OnlineFeatureEngine(redis_ops)
    engine.on_event(make_candle("BTC", 60_000, close=100.0, volume=10.0))
    engine.on_event(make_candle("BTC", 60_000, close=101.0, volume=12.0))
    engine.on_event(make_candle("BTC", 60_000, close=102.0, volume=15.0))

    members = redis_ops.sorted_set_rev_range_by_rank("hl:closed_candles:BTC:1m", 0, -1)
    assert len(members) == 1, "in-progress updates must not accumulate members"
    candle = json.loads(members[0])
    assert candle["close"] == 102.0
    assert candle["volume"] == 15.0


def test_closed_candles_distinct_bars_accumulate(redis_ops):
    engine = OnlineFeatureEngine(redis_ops)
    for i in range(5):
        engine.on_event(make_candle("BTC", 60_000 * (i + 1), close=100.0 + i))

    members = redis_ops.sorted_set_rev_range_by_rank("hl:closed_candles:BTC:1m", 0, -1)
    assert len(members) == 5


def test_candle_agg_in_progress_updates_do_not_double_count_volume():
    """In-progress re-deliveries of the same 1m bar replace in the 5m bucket.

    Three snapshots of minute 0 (volume growing 10→30) then minutes 1-5 close
    the first 5m bucket: its volume must use the LAST snapshot of minute 0,
    not the sum of all three.
    """
    agg = CandleAggregator()
    agg.on_1m_close(make_candle("BTC", 0, close=100.0, volume=10.0))
    agg.on_1m_close(make_candle("BTC", 0, close=101.0, volume=20.0))
    agg.on_1m_close(make_candle("BTC", 0, close=102.0, volume=30.0))
    for i in range(1, 5):
        agg.on_1m_close(make_candle("BTC", 60_000 * i, close=100.0, volume=5.0))
    bars = agg.on_1m_close(make_candle("BTC", 300_000, close=100.0, volume=5.0))

    five_m = [b for b in bars if b.timeframe == "5m"]
    assert len(five_m) == 1
    assert five_m[0].volume == 30.0 + 4 * 5.0
    assert five_m[0].bar_count == 5


# ---------------------------------------------------------------------------
# Fix regression: higher-TF chart lag — the forming bar must be persisted live,
# and 1h must be aggregated. (brief: fix-hl-chart-mark-lag)
# ---------------------------------------------------------------------------


def test_fix_in_progress_5m_bar_persisted_before_close(redis_ops):
    """In-progress 5m bar is written to the sorted set before its bucket closes.

    Root cause of the chart-lags-mark bug: the aggregator only persisted a
    higher-TF bar at the bucket boundary, so the chart showed the last *closed*
    5m bar (up to 5 min stale) while MARK was live. Feed 3 distinct 1m bars
    inside 5m bucket 0 (no boundary crossing) and assert the 5m sorted set
    already holds the forming bar, tracking the latest 1m close.
    """
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"
    # 5m bucket 0 spans [0, 300_000); none of these cross the boundary
    engine.on_event(make_candle(symbol, ts_ms=0, close=100.0))
    engine.on_event(make_candle(symbol, ts_ms=60_000, close=110.0))
    engine.on_event(make_candle(symbol, ts_ms=120_000, close=120.0))

    members = redis_ops.sorted_set_rev_range_by_rank("hl:closed_candles:BTC:5m", 0, -1)
    assert len(members) == 1, "forming 5m bar must be persisted (one member for bucket 0)"
    bar = json.loads(members[0])
    assert bar["time"] == 0, "5m bar ts == first 1m bar of the bucket"
    assert bar["close"] == 120.0, "in-progress 5m close tracks the latest 1m close"
    assert bar["high"] == 121.0, "high aggregates across the forming bar"


def test_fix_in_progress_5m_write_does_not_advance_5m_ta(redis_ops):
    """Persisting the forming 5m bar must NOT advance 5m TA indicators.

    Guards the fix's core constraint: partial bars are chart-writes only, never
    routed through the TA path — otherwise EMA/ATR would update on non-final
    closes (the same defect already tracked for 1m). Within one 5m bucket no 5m
    bar has truly closed, so all 5m TA must remain None.
    """
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"
    engine.on_event(make_candle(symbol, ts_ms=0, close=100.0))
    engine.on_event(make_candle(symbol, ts_ms=60_000, close=110.0))
    engine.on_event(make_candle(symbol, ts_ms=120_000, close=120.0))

    snap = engine.get_snapshot(symbol)
    assert snap["ema9_5m"] is None, "5m EMA must not advance on in-progress bars"
    assert snap["ema20_5m"] is None
    assert snap["atr_5m"] is None, "5m ATR must not advance on in-progress bars"


def test_fix_1h_boundary_emits_1h_closed_bar():
    """Crossing the 1h boundary emits exactly one 1h ClosedBar (was never produced)."""
    agg = CandleAggregator()
    agg.on_1m_close(make_candle("BTC", ts_ms=0, close=100.0))
    agg.on_1m_close(make_candle("BTC", ts_ms=1_800_000, close=110.0))
    bars = agg.on_1m_close(make_candle("BTC", ts_ms=3_600_000, close=120.0))

    one_h = [b for b in bars if b.timeframe == "1h"]
    assert len(one_h) == 1, "crossing the 1h boundary must emit one 1h bar"
    assert one_h[0].open_ts_ms == 0
    assert one_h[0].close == 110.0, "1h close = last 1m bar in the closed bucket"
    assert one_h[0].bar_count == 2


def test_fix_1h_bar_persisted_to_sorted_set(redis_ops):
    """1h closed bar reaches hl:closed_candles:{sym}:1h.

    Secondary root cause: 1h was never aggregated, so the 1h chart was served
    entirely from a 3600s-stale REST cache.
    """
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"
    engine.on_event(make_candle(symbol, ts_ms=0, close=100.0))
    engine.on_event(make_candle(symbol, ts_ms=1_800_000, close=110.0))
    engine.on_event(make_candle(symbol, ts_ms=3_600_000, close=120.0))

    members = redis_ops.sorted_set_rev_range_by_rank("hl:closed_candles:BTC:1h", 0, -1)
    times = sorted(json.loads(m)["time"] for m in members)
    assert 0 in times, "closed 1h bucket-0 bar must be persisted at ts=0"


# ---------------------------------------------------------------------------
# StreamingSMA — direct unit tests (AC #7)
# ---------------------------------------------------------------------------


def test_streaming_sma_warmup():
    """Returns None until `period` values have been seen."""
    sma = StreamingSMA(period=5)
    for i in range(4):
        result = sma.update(float(i + 1))
        assert result is None, f"Expected None at update {i + 1}, got {result}"


def test_streaming_sma_correctness():
    """Returns the simple mean of the last `period` values after warmup."""
    sma = StreamingSMA(period=4)
    values = [2.0, 4.0, 6.0, 8.0]
    result = None
    for v in values:
        result = sma.update(v)
    assert result == pytest.approx(5.0)  # (2+4+6+8)/4


def test_streaming_sma_window_slide():
    """Old values are evicted; only the last `period` values contribute to the mean."""
    sma = StreamingSMA(period=3)
    # First window: [1, 2, 3] → mean=2.0
    sma.update(1.0)
    sma.update(2.0)
    result = sma.update(3.0)
    assert result == pytest.approx(2.0)
    # Slide in 100 → window: [2, 3, 100] → mean=35.0
    result = sma.update(100.0)
    assert result == pytest.approx((2.0 + 3.0 + 100.0) / 3.0)


def test_streaming_sma_period_one():
    """Period=1: returns the value immediately, no warmup."""
    sma = StreamingSMA(period=1)
    result = sma.update(42.0)
    assert result == pytest.approx(42.0)


# ---------------------------------------------------------------------------
# OnlineFeatureEngine — volume features (AC #6, #7)
# ---------------------------------------------------------------------------


def _feed_bars(engine: OnlineFeatureEngine, symbol: str, count: int, volume: float = 100.0, close: float = 100.0) -> None:
    """Feed `count` distinct 1m bars."""
    for i in range(count):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), close=close, volume=volume))


def test_volume_1m_warmup_then_populated(redis_ops):
    """volume_1m is None before any 1m bar; non-None after the first bar."""
    engine = OnlineFeatureEngine(redis_ops)
    symbol = "BTC"
    snap_before = engine.get_snapshot(symbol)
    assert snap_before["volume_1m"] is None, "volume_1m must be None before any bar"

    engine.on_event(make_candle(symbol, ts_ms=60_000, volume=250.0))
    snap_after = engine.get_snapshot(symbol)
    assert snap_after["volume_1m"] == pytest.approx(250.0), "volume_1m must equal the closed bar's volume"


def test_rel_volume_warmup_none(redis_ops):
    """rel_volume_1m is None during SMA warmup (fewer than volume_sma_window bars)."""
    engine = OnlineFeatureEngine(redis_ops, volume_sma_window=20)
    symbol = "ETH"
    for i in range(19):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), volume=100.0))
    snap = engine.get_snapshot(symbol)
    assert snap["rel_volume_1m"] is None, "rel_volume_1m must be None during SMA warmup"


def test_rel_volume_spike(redis_ops):
    """After SMA warmup, a volume spike gives rel_volume_1m > 1."""
    engine = OnlineFeatureEngine(redis_ops, volume_sma_window=10)
    symbol = "BTC"
    # Feed 10 bars with volume=100 to prime the SMA
    for i in range(10):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), volume=100.0))
    # SMA now ready; feed a spike bar
    engine.on_event(make_candle(symbol, ts_ms=60_000 * 11, volume=300.0))
    snap = engine.get_snapshot(symbol)
    assert snap["rel_volume_1m"] is not None
    assert snap["rel_volume_1m"] > 1.0, "3× volume spike must yield rel_volume_1m > 1"


def test_rel_volume_below_one_on_low_vol(redis_ops):
    """A sub-average volume bar gives rel_volume_1m < 1."""
    engine = OnlineFeatureEngine(redis_ops, volume_sma_window=5)
    symbol = "ETH"
    for i in range(5):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), volume=200.0))
    engine.on_event(make_candle(symbol, ts_ms=60_000 * 6, volume=50.0))
    snap = engine.get_snapshot(symbol)
    assert snap["rel_volume_1m"] is not None
    assert snap["rel_volume_1m"] < 1.0, "sub-average volume must yield rel_volume_1m < 1"


# ---------------------------------------------------------------------------
# OnlineFeatureEngine — range level features (AC #1–#5)
# ---------------------------------------------------------------------------


def test_range_features_none_during_warmup(redis_ops):
    """Range features are None before min_bars closed 1m bars (AC #1)."""
    engine = OnlineFeatureEngine(redis_ops, range_min_bars=10)
    symbol = "BTC"
    for i in range(9):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=105.0, low=95.0, close=100.0))
    snap = engine.get_snapshot(symbol)
    for key in ("range_high", "range_low", "range_mid", "range_key_upper", "range_key_lower", "range_pct", "range_span_bps"):
        assert snap[key] is None, f"Expected {key}=None during warmup, got {snap[key]}"


def test_range_features_populated_at_min_bars(redis_ops):
    """All range features are non-None once min_bars prior bars exist (AC #1).

    Levels are computed from the prior window, so min_bars+1 events are needed
    for the first non-None snapshot.
    """
    engine = OnlineFeatureEngine(redis_ops, range_min_bars=10)
    symbol = "BTC"
    for i in range(11):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=105.0, low=95.0, close=100.0))
    snap = engine.get_snapshot(symbol)
    for key in ("range_high", "range_low", "range_mid", "range_key_upper", "range_key_lower", "range_pct", "range_span_bps"):
        assert snap[key] is not None, f"Expected {key} non-None at min_bars+1, got None"


def test_range_high_low_track_fed_series(redis_ops):
    """range_high/range_low reflect the max/min of the prior window bars (AC #2)."""
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=200, range_min_bars=5)
    symbol = "ETH"
    highs = [110.0, 115.0, 108.0, 120.0, 112.0]
    lows = [90.0, 85.0, 92.0, 88.0, 95.0]
    for i, (h, l) in enumerate(zip(highs, lows)):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=h, low=l, close=(h + l) / 2))
    # Feed a 6th neutral bar to trigger levels from the 5-bar prior window
    engine.on_event(make_candle(symbol, ts_ms=60_000 * 6, high=100.0, low=100.0, close=100.0))
    snap = engine.get_snapshot(symbol)
    assert snap["range_high"] == pytest.approx(max(highs))
    assert snap["range_low"] == pytest.approx(min(lows))


def test_range_five_levels_ordering(redis_ops):
    """Strict ordering: range_low < range_key_lower < range_mid < range_key_upper < range_high (AC #3)."""
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=200, range_min_bars=5)
    symbol = "BTC"
    for i in range(6):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=200.0, low=100.0, close=150.0))
    snap = engine.get_snapshot(symbol)
    assert snap["range_low"] < snap["range_key_lower"]
    assert snap["range_key_lower"] < snap["range_mid"]
    assert snap["range_mid"] < snap["range_key_upper"]
    assert snap["range_key_upper"] < snap["range_high"]


def test_range_pct_in_range(redis_ops):
    """range_pct is in [0,1] for price within the range (AC #4)."""
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=200, range_min_bars=5)
    symbol = "BTC"
    # Feed bars with high=200, low=100; close=150 is the midpoint → pct ~0.5
    for i in range(6):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=200.0, low=100.0, close=150.0))
    snap = engine.get_snapshot(symbol)
    assert snap["range_pct"] is not None
    assert 0.0 <= snap["range_pct"] <= 1.0
    assert snap["range_pct"] == pytest.approx(0.5)


def test_range_span_bps_math(redis_ops):
    """range_span_bps = (range_high - range_low) / range_mid * 10_000 (AC #5)."""
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=200, range_min_bars=5)
    symbol = "ETH"
    for i in range(6):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=110.0, low=90.0, close=100.0))
    snap = engine.get_snapshot(symbol)
    mid = (110.0 + 90.0) / 2  # 100.0
    expected = (110.0 - 90.0) / mid * 10_000  # 2000.0
    assert snap["range_span_bps"] == pytest.approx(expected)


def test_range_window_eviction(redis_ops):
    """A spike that scrolls past the window no longer sets range_high (AC #2)."""
    window = 10
    min_bars = 5
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=window, range_min_bars=min_bars)
    symbol = "BTC"

    # Prime warmup
    for i in range(min_bars):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=105.0, low=95.0, close=100.0))

    # Feed spike — levels on this event still reflect the pre-spike prior window
    engine.on_event(make_candle(symbol, ts_ms=60_000 * (min_bars + 1), high=999.0, low=1.0, close=500.0))
    # Feed one more normal bar to trigger levels from the prior window that includes the spike
    engine.on_event(make_candle(symbol, ts_ms=60_000 * (min_bars + 2), high=105.0, low=95.0, close=100.0))
    snap_spike = engine.get_snapshot(symbol)
    assert snap_spike["range_high"] == pytest.approx(999.0), "spike must dominate while in window"

    # Evict the spike by feeding window+1 more normal bars
    for j in range(window + 1):
        idx = min_bars + 3 + j
        engine.on_event(make_candle(symbol, ts_ms=60_000 * idx, high=105.0, low=95.0, close=100.0))

    snap_after = engine.get_snapshot(symbol)
    assert snap_after["range_high"] < 200.0, "spike must be evicted after scrolling past window"
    assert snap_after["range_low"] > 50.0, "spike low must be evicted after scrolling past window"


def test_all_nine_new_keys_in_snapshot(redis_ops):
    """All nine new feature keys are present in get_snapshot() (AC #8)."""
    engine = OnlineFeatureEngine(redis_ops)
    snap = engine.get_snapshot("BTC")
    new_keys = [
        "volume_1m", "rel_volume_1m",
        "range_high", "range_low", "range_mid",
        "range_key_upper", "range_key_lower",
        "range_pct", "range_span_bps",
    ]
    for key in new_keys:
        assert key in snap, f"Key '{key}' must be in get_snapshot()"
        assert snap[key] is None, f"Key '{key}' must be None during warmup"


def test_existing_snapshot_keys_unchanged_during_warmup(redis_ops):
    """Pre-existing snapshot keys are present and None-only-during-warmup (AC #9).

    Ensures the new features don't disturb the existing snapshot structure.
    """
    engine = OnlineFeatureEngine(redis_ops)
    snap = engine.get_snapshot("BTC")
    # Pre-existing keys that existed before this feature set
    pre_existing = ["atr_1m", "ema9_1m", "vwap_1m", "adx_1m", "bb_upper_1m", "spread_bps", "funding_rate"]
    for key in pre_existing:
        assert key in snap, f"Pre-existing key '{key}' must still be in snapshot"


def test_range_fail_safe_never_raises(redis_ops):
    """Degenerate inputs (all same price) never raise (AC #10)."""
    engine = OnlineFeatureEngine(redis_ops, range_min_bars=5)
    symbol = "BTC"
    # All bars at exact same price — span = 0
    for i in range(6):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=100.0, low=100.0, close=100.0))
    # Must not raise; range_pct must be None (degenerate span)
    snap = engine.get_snapshot(symbol)
    assert snap["range_pct"] is None, "range_pct must be None for degenerate zero-span range"
    assert snap["range_span_bps"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# OnlineFeatureEngine — volume-profile structural levels
# ---------------------------------------------------------------------------

_VP_KEYS = (
    "vp_poc", "vp_vah", "vp_val",
    "vp_lvn_above", "vp_lvn_below", "vp_hvn_above", "vp_hvn_below",
)


def test_vp_features_none_during_warmup(redis_ops):
    """All vp_* keys are present but None before min_bars prior 1m bars exist."""
    engine = OnlineFeatureEngine(redis_ops, range_min_bars=10)
    symbol = "BTC"
    for i in range(9):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=105.0, low=95.0, close=100.0))
    snap = engine.get_snapshot(symbol)
    for key in _VP_KEYS:
        assert key in snap, f"{key} must be in get_snapshot()"
        assert snap[key] is None, f"Expected {key}=None during warmup, got {snap[key]}"


def test_vp_levels_populated_at_min_bars(redis_ops):
    """POC / value area go non-None on the (min_bars + 1)-th bar, alongside range_*."""
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=200, range_min_bars=10)
    symbol = "BTC"
    for i in range(11):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=105.0, low=95.0, close=100.0))
    snap = engine.get_snapshot(symbol)
    for key in ("vp_poc", "vp_vah", "vp_val"):
        assert snap[key] is not None, f"Expected {key} non-None at min_bars+1, got None"
    assert snap["vp_val"] <= snap["vp_poc"] <= snap["vp_vah"]
    # Same warmup bar as the quartile levels — the two families must arrive together.
    assert snap["range_high"] is not None


def test_vp_poc_tracks_the_volume_weighted_price(redis_ops):
    """A heavily-traded price band pulls the POC to it, not to the geometric mid."""
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=200, range_min_bars=5)
    symbol = "ETH"
    # Two thin bars set a wide 90..110 window; the volume all trades near 96.
    for i in range(2):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=110.0, low=90.0, close=100.0, volume=1.0))
    for i in range(2, 12):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=96.5, low=95.5, close=96.0, volume=1000.0))
    engine.on_event(make_candle(symbol, ts_ms=60_000 * 13, high=96.5, low=95.5, close=96.0, volume=1000.0))

    snap = engine.get_snapshot(symbol)
    assert 95.0 <= snap["vp_poc"] <= 97.0, f"POC must sit in the traded band, got {snap['vp_poc']}"
    # The quartile mid is blind to volume and sits ~10 points away — the whole point.
    assert snap["range_mid"] == pytest.approx(100.0)


def test_vp_fail_safe_never_raises(redis_ops):
    """A zero-span window yields None vp_* levels rather than raising."""
    engine = OnlineFeatureEngine(redis_ops, range_min_bars=5)
    symbol = "BTC"
    for i in range(6):
        engine.on_event(make_candle(symbol, ts_ms=60_000 * (i + 1), high=100.0, low=100.0, close=100.0))
    snap = engine.get_snapshot(symbol)
    for key in _VP_KEYS:
        assert snap[key] is None, f"{key} must be None for a degenerate zero-span window"


def test_vp_keys_in_htf_interval_snapshot(redis_ops):
    """The per-interval HTF snapshot carries the vp_* family under generic keys."""
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=200, range_min_bars=5)
    for i in range(6):
        engine.warmup_htf_bar("BTC", ClosedBar(
            symbol="BTC", timeframe="1d", open_ts_ms=86_400_000 * (i + 1),
            open=100.0, high=105.0, low=95.0, close=100.0,
            volume=1000.0, trades=50, bar_count=1440,
        ))

    snap = json.loads(redis_ops.string_get(hl_features_interval("BTC", "1d")))
    for key in _VP_KEYS:
        assert key in snap, f"{key} missing from the per-interval HTF snapshot"
    assert snap["vp_poc"] is not None, "vp_poc must be warm after min_bars+1 HTF bars"
