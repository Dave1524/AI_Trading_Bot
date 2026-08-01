"""Gap-free HTF candles — C2 (Net-Edge Reset, story 258).

A 15m/1h strategy must never see a phantom bar (a bucket the aggregator fabricates
data for) or two disjoint stretches of real data silently glued into one bar across
a data-feed gap. This module feeds ``CandleAggregator`` (and, end-to-end, the live
``OnlineFeatureEngine`` -> ``hl:closed_candles:{sym}:{tf}`` Redis path) a 1m stream
with a deliberate 3-bar hole straddling BOTH a 15m and a 1h bucket boundary, and
pins:

  1. No phantom bar — every emitted ClosedBar is built ONLY from 1m bars actually
     delivered (``bar_count`` reflects the real count, never the full bucket size).
  2. No merge across the gap — the bucket immediately after the gap starts fresh
     from the first POST-gap 1m bar, never splicing pre-gap and post-gap data into
     one bar.
  3. The closed-candle series (aggregator output AND the Redis-persisted
     ``hl:closed_candles`` sorted set) is strictly increasing in ``open_ts_ms`` at
     both 15m and 1h — no duplicate or out-of-order bucket.
"""

from __future__ import annotations

import json

from domain.events import Candle
from domain.types import Timeframe
from features.online import OnlineFeatureEngine
from market_data.candles import CandleAggregator, ClosedBar
from redis_layer.keys import hl_closed_candles

_MIN_MS = 60_000
_SYMBOL = "BTC"

# A bit over 3 hours (200 minutes) of 1m bars, minutes 118/119/120 missing
# entirely — a 3-bar hole straddling BOTH the 15m bucket boundary at minute 120
# (105-119 vs 120-134) AND the 1h bucket boundary at minute 120 (60-119 vs
# 120-179). Extends to minute 199 (not just 179) so the bucket immediately after
# the gap actually CLOSES (on_1m_close only emits a bucket once a bar in the next
# bucket arrives) instead of staying a forever-open partial.
_TOTAL_MIN = 200
_GAP_MIN = {118, 119, 120}


def _candle(minute: int) -> Candle:
    close = 100.0 + (minute % 7) * 0.5
    return Candle(
        exchange_ts=minute * _MIN_MS,
        market=_SYMBOL,
        timeframe=Timeframe.M1,
        open=close - 0.1,
        high=close + 0.3,
        low=close - 0.3,
        close=close,
        volume=1.0,
        trades=3,
    )


def _stream() -> list[Candle]:
    return [_candle(m) for m in range(_TOTAL_MIN) if m not in _GAP_MIN]


def _emit_all(agg: CandleAggregator) -> list[ClosedBar]:
    bars: list[ClosedBar] = []
    for candle in _stream():
        bars.extend(agg.on_1m_close(candle))
    return bars


def _assert_strictly_increasing(bars: list[ClosedBar]) -> None:
    ts = [b.open_ts_ms for b in bars]
    assert ts == sorted(ts), f"not sorted: {ts}"
    assert len(ts) == len(set(ts)), f"duplicate open_ts_ms: {ts}"
    for a, b in zip(ts, ts[1:]):
        assert b > a, f"not strictly increasing: {a} -> {b}"


# ---------------------------------------------------------------------------
# CandleAggregator — unit level
# ---------------------------------------------------------------------------


def test_gap_produces_no_phantom_bar_and_stays_strictly_increasing_15m() -> None:
    agg = CandleAggregator()
    bars = [b for b in _emit_all(agg) if b.timeframe == "15m"]

    _assert_strictly_increasing(bars)

    # Every present-minute bucket is represented — no bucket vanished — and no
    # bucket has MORE bars than 15 (which would mean a phantom/duplicate fill).
    assert all(1 <= b.bar_count <= 15 for b in bars)

    # The bucket straddling the gap (minutes 105-119) is short exactly the 2
    # missing minutes it actually lost (118, 119) — a real partial bar, not a
    # phantom-filled full one.
    straddling = next(b for b in bars if b.open_ts_ms == 105 * _MIN_MS)
    assert straddling.bar_count == 13  # minutes 105..117 present = 13 bars

    # The bucket immediately after the gap (minutes 120-134) starts from the
    # first REAL post-gap bar (minute 121) — proves no merge across the gap
    # (a merge would carry the earlier bucket's open_ts_ms or bar data forward).
    post_gap = next(b for b in bars if 120 * _MIN_MS <= b.open_ts_ms < 135 * _MIN_MS)
    assert post_gap.open_ts_ms == 121 * _MIN_MS
    assert post_gap.bar_count == 14  # minutes 121..134 present = 14 bars


def test_gap_produces_no_phantom_bar_and_stays_strictly_increasing_1h() -> None:
    agg = CandleAggregator()
    bars = [b for b in _emit_all(agg) if b.timeframe == "1h"]

    _assert_strictly_increasing(bars)
    assert all(1 <= b.bar_count <= 60 for b in bars)

    # First hour bucket (minutes 0-59): complete, no gap touches it.
    first_hour = next(b for b in bars if b.open_ts_ms == 0)
    assert first_hour.bar_count == 60

    # Second hour bucket (minutes 60-119) loses exactly the 2 minutes inside it
    # (118, 119) — real partial data, not a phantom-filled 60-bar bucket.
    second_hour = next(b for b in bars if b.open_ts_ms == 60 * _MIN_MS)
    assert second_hour.bar_count == 58  # minutes 60..117 present = 58 bars

    # Third hour bucket starts fresh at the first REAL post-gap bar (minute
    # 121, since minute 120 is also missing) — no splice with the second hour.
    third_hour = next(b for b in bars if 120 * _MIN_MS <= b.open_ts_ms < 180 * _MIN_MS)
    assert third_hour.open_ts_ms == 121 * _MIN_MS
    assert third_hour.bar_count == 59  # minutes 121..179 present = 59 bars


def test_gap_does_not_emit_a_bar_for_a_bucket_with_zero_real_bars() -> None:
    """If an ENTIRE bucket's data were missing (not this fixture's 3-min hole, but
    the general rule), the aggregator must stay silent for it rather than emit an
    empty/phantom bar — pinned directly against the `if self._Nh_bars:` guards."""
    agg = CandleAggregator()
    # Feed only minute 0, then jump straight to minute 121 — the entire 1h bucket
    # [60,120) never receives a single real bar.
    bars = agg.on_1m_close(_candle(0))
    bars += agg.on_1m_close(_candle(121))
    hourly = [b for b in bars if b.timeframe == "1h"]
    # Only the [0,60) bucket (1 bar) is emitted when bucket [120,180) opens;
    # no phantom bar is manufactured for the entirely-skipped [60,120) bucket.
    assert len(hourly) == 1
    assert hourly[0].open_ts_ms == 0
    assert hourly[0].bar_count == 1


# ---------------------------------------------------------------------------
# End-to-end: OnlineFeatureEngine -> hl:closed_candles Redis sorted set
# ---------------------------------------------------------------------------


def test_gap_leaves_redis_closed_candle_series_strictly_increasing(redis_ops) -> None:
    engine = OnlineFeatureEngine(redis_ops)
    for candle in _stream():
        engine.on_event(candle)

    for tf in ("15m", "1h"):
        members = redis_ops.sorted_set_range(hl_closed_candles(_SYMBOL, tf), "-inf", "+inf")
        times = [json.loads(member)["time"] for member, _score in members]
        assert times == sorted(times), f"{tf} closed-candle series not sorted: {times}"
        assert len(times) == len(set(times)), f"{tf} closed-candle series has duplicates: {times}"
        for a, b in zip(times, times[1:]):
            assert b > a, f"{tf} closed-candle series not strictly increasing: {a} -> {b}"
