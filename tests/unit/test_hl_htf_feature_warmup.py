"""Cold-restart HTF (15m/1h) feature warmup — C2 (Net-Edge Reset, story 258).

Before a 15m/1h strategy can exist, its indicators must be non-None within one bar
of a cold restart — not dark for the hours it takes to accrue enough live closes.
15m/1h have no dedicated HTF backfill path (``_HTF_BACKFILL_DEPTHS`` in
``hl_data_pipeline.py`` only seeds 4h/1d directly); they warm ENTIRELY from the 1m
replay (``CandleBackfiller.fetch`` → ``OnlineFeatureEngine.on_event`` →
``CandleAggregator`` derives the 15m/1h closes from the replayed 1m history — the
same aggregator path live bars use, so no train-serve skew).

This test is driven by the REAL ``_DEFAULT_LOOKBACK_MIN`` constant, not a
hand-picked bar count, so a future regression that shrinks the lookback (or a
change to the underlying warmup arithmetic) fails here first, not silently in prod
as a several-hour (or several-day) dark window (the 2026-06-30 adx_15m incident
this generalizes).

The binding constraint turned out NOT to be StreamingADX(14) (~30 closed bars) as
the brief's premise assumed, but RollingRangeLevels / RollingVolumeProfile's
``min_bars=RANGE_MIN_BARS_DEFAULT`` (60) — the first non-None level needs
``min_bars + 1`` = 61 CLOSED bars of the TARGET interval's own cadence (see
features/range_levels.py), which for 1h is 61 h vs ADX's ~30 h. See
venues/hyperliquid/backfill.py's ``_DEFAULT_LOOKBACK_MIN`` comment for the full
arithmetic; this test pins the resulting invariant so a future change to either
constant cannot silently regress the warmup below the real floor.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from features.online import OnlineFeatureEngine
from redis_layer.keys import hl_features_interval
from venues.hyperliquid.backfill import _DEFAULT_LOOKBACK_MIN, CandleBackfiller

_MIN_MS = 60_000

# The binding warmup constraint for each interval: RollingRangeLevels / RollingVolumeProfile
# need min_bars + 1 = 61 CLOSED bars of that interval before the first non-None level
# (RANGE_MIN_BARS_DEFAULT=60, features/range_levels.py) — more binding than
# StreamingADX(14)'s ~30-bar floor (features/ta.py).
_WARMUP_BARS_FLOOR = 61
_INTERVAL_MIN = {"15m": 15, "1h": 60}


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


@pytest.mark.parametrize("interval", ["15m", "1h"])
def test_default_lookback_seeds_enough_bars_for_htf_warmup(interval: str) -> None:
    """Arithmetic invariant: the default lookback must seed >= 61 closed bars of
    `interval` (the range/vp floor — the real binding constraint), mirrored for both
    15m and 1h so a future interval addition (or a lookback regression) fails this
    assertion instead of shipping a silent dark window."""
    bars_seeded = _DEFAULT_LOOKBACK_MIN // _INTERVAL_MIN[interval]
    assert bars_seeded >= _WARMUP_BARS_FLOOR, (
        f"_DEFAULT_LOOKBACK_MIN={_DEFAULT_LOOKBACK_MIN} seeds only {bars_seeded} "
        f"closed {interval} bars (< {_WARMUP_BARS_FLOOR} the {interval} range/vp warmup needs)"
    )


@pytest.mark.parametrize("interval", ["15m", "1h"])
def test_default_lookback_warms_htf_features_on_cold_restart(redis_ops, interval: str) -> None:
    """Replaying the REAL default-lookback window of 1m candles through the actual
    startup backfill path (CandleBackfiller.fetch -> OnlineFeatureEngine.on_event,
    exactly what HLDataPipelineAgent._backfill_symbol does) must leave `interval`'s
    atr / adx / bb / range levels non-None — the cold-restart warmup acceptance
    criterion, driven by the real constant rather than a hand-picked bar count."""
    bucket_min = _INTERVAL_MIN[interval]
    px = 100.0
    rows = []
    for i in range(_DEFAULT_LOOKBACK_MIN):
        # Trend flips once per interval bucket so ADX accrues real directional
        # movement (DX > 0) instead of flatlining to a degenerate zero.
        px += 1.0 if (i // bucket_min) % 2 == 0 else -1.0
        open_ms = _MIN_MS * i
        rows.append(_row(open_ms, close_ms=open_ms + _MIN_MS - 1, close=px))

    info = MagicMock()
    info.get_candle_snapshot.return_value = rows
    bf = CandleBackfiller(info)  # default lookback — the production path

    candles = bf.fetch("BTC", _MIN_MS * _DEFAULT_LOOKBACK_MIN)

    engine = OnlineFeatureEngine(redis_ops)
    for candle in candles:
        engine.on_event(candle)

    raw = redis_ops.string_get(hl_features_interval("BTC", interval))
    assert raw is not None, f"no {interval} snapshot written by the backfill replay"
    snap = json.loads(raw)

    for key in ("atr", "adx", "bb_upper", "bb_mid", "bb_lower", "range_high", "range_low"):
        assert snap[key] is not None, (
            f"{interval} {key!r} still None after a full default-lookback "
            f"({_DEFAULT_LOOKBACK_MIN} min) cold-restart replay — dark window"
        )
