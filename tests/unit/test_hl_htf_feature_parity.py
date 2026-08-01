"""Live≡research HTF (15m/1h) feature-parity gate — C2 (Net-Edge Reset, story 258).

RESEARCH-001's train-serve-skew guard (``test_hl_research_feature_parity.py``) only
covered the 1m baseline; its own docstring flagged "HTF (5m/15m+) aggregation parity"
as a Phase-1 follow-up. This module closes that gap for 15m/1h: replays one shared 1m
candle stream through BOTH the live ``OnlineFeatureEngine`` (reading its per-interval
Redis snapshot at ``hl:features:{sym}:{tf}:latest``) and the research
``ResearchFeatureBuilder.build_htf`` (RESEARCH-001 §9 — research-only, never imported
by live code), and asserts the per-bar-close snapshots are identical across the
shared generic-key feature set (``HTF_PARITY_FEATURE_KEYS``).

Both sides derive 15m/1h bars from the SAME ``CandleAggregator`` wall-clock bucketing
and advance the SAME per-interval TA family via the SAME pure ``features.*``
primitives — any divergence here is a train-serve-skew bug, not a tolerance to widen.
"""

from __future__ import annotations

import json

from domain.events import Candle
from domain.types import Timeframe
from features.online import OnlineFeatureEngine
from redis_layer.keys import hl_features_interval
from research.feature_builder import HTF_PARITY_FEATURE_KEYS, ResearchFeatureBuilder

# Small range warmup so range_*/vp_* go non-None within the fixture at BOTH 15m and
# 1h, making parity cover real computed values (not just None==None). Both sides
# MUST share these kwargs.
_RANGE_WINDOW = 40
_RANGE_MIN = 3
# 2000 minutes of 1m history -> 133 closed 15m bars, 33 closed 1h bars: past
# StreamingADX(14)'s ~29-bar floor at BOTH intervals so the non-null guard below
# covers adx too, not just atr/range/vp (which warm far sooner).
_N_MIN = 2000
_BAR_MS = 60_000
_SYMBOL = "BTC"
# Identity/bookkeeping fields of the per-interval snapshot — not features, so they are
# excluded when comparing the live payload against HTF_PARITY_FEATURE_KEYS.
_SNAPSHOT_METADATA_KEYS = {"symbol", "interval", "updated_ts_ms"}


def _candle(i: int) -> Candle:
    """Deterministic, varied 1m OHLCV at ts = i * 60s (trend flips hourly so ADX
    accrues real directional movement instead of flatlining to zero)."""
    close = 100.0 + (i % 7) - 3.0 + (1.0 if (i // 60) % 2 == 0 else -1.0) * (i % 20) * 0.05
    return Candle(
        exchange_ts=i * _BAR_MS,
        market=_SYMBOL,
        timeframe=Timeframe.M1,
        open=close - 0.2,
        high=close + 0.5 + (i % 3) * 0.2,
        low=close - 0.5 - (i % 4) * 0.15,
        close=close,
        volume=10.0 + (i % 5) * 2.0,
        trades=5 + i % 4,
    )


def _fixture() -> list[Candle]:
    return [_candle(i) for i in range(_N_MIN)]


def _engine_htf_snapshots(redis_ops, interval: str) -> list[dict]:
    """One snapshot per REAL closed `interval` bar, in order — captured by watching
    the per-interval Redis key for a change in updated_ts_ms (== the bar's
    open_ts_ms; the per-interval snapshot is only rewritten on a genuine bar
    close, never on a forming/partial bar — see OnlineFeatureEngine._on_candle)."""
    engine = OnlineFeatureEngine(
        redis_ops, range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN
    )
    key = hl_features_interval(_SYMBOL, interval)
    snaps: list[dict] = []
    last_ts: int | None = None
    for candle in _fixture():
        engine.on_event(candle)
        raw = redis_ops.string_get(key)
        if raw is None:
            continue
        snap = json.loads(raw)
        if snap["updated_ts_ms"] != last_ts:
            snaps.append(snap)
            last_ts = snap["updated_ts_ms"]
    return snaps


def _assert_htf_parity(engine_snaps: list[dict], builder_snaps: list[dict]) -> None:
    assert len(engine_snaps) == len(builder_snaps) > 0
    for idx, (eng, bld) in enumerate(zip(engine_snaps, builder_snaps)):
        for key in HTF_PARITY_FEATURE_KEYS:
            ev, bv = eng[key], bld[key]
            assert ev == bv or (ev is None and bv is None), (
                f"HTF parity drift at bar {idx}, key {key!r}: engine={ev!r} builder={bv!r}"
            )


def test_hl_htf_feature_parity_15m(redis_ops) -> None:
    engine_snaps = _engine_htf_snapshots(redis_ops, "15m")
    builder = ResearchFeatureBuilder(range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN)
    builder_snaps = builder.build_htf(_fixture(), "15m")
    _assert_htf_parity(engine_snaps, builder_snaps)


def test_hl_htf_feature_parity_1h(redis_ops) -> None:
    engine_snaps = _engine_htf_snapshots(redis_ops, "1h")
    builder = ResearchFeatureBuilder(range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN)
    builder_snaps = builder.build_htf(_fixture(), "1h")
    _assert_htf_parity(engine_snaps, builder_snaps)


def test_hl_htf_feature_parity_covers_non_null_features() -> None:
    """Guard against a vacuous None==None pass — the fixture must warm real HTF
    features at both intervals."""
    for interval in ("15m", "1h"):
        builder = ResearchFeatureBuilder(range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN)
        last = builder.build_htf(_fixture(), interval)[-1]
        for key in ("atr", "adx", "range_high", "vp_poc", "mark_px"):
            assert last[key] is not None, f"{interval} {key!r} never warmed — parity would be vacuous"


def test_parity_key_list_covers_every_live_htf_snapshot_field(redis_ops) -> None:
    """HTF_PARITY_FEATURE_KEYS must EQUAL the live snapshot's candle-derived fields.

    The key list is hand-declared in the research module while the live snapshot is
    built independently in ``features/online.py::_write_htf_snapshot``. Nothing else
    forces the two to agree, so a field added to the live snapshot would fall
    silently OUTSIDE parity: every assertion above would stay green while no longer
    covering the new field — coverage narrowing without a red test. Asserting set
    EQUALITY (not a subset) also catches the reverse drift, a parity key the live
    engine stopped publishing.

    Candle-only replay, so the live-only micro/macro overlay (spread_bps,
    funding_rate, ...) is empty by construction and cannot pollute the comparison —
    that overlay is deliberately out of parity scope (batch replay has no book).
    """
    snap = _engine_htf_snapshots(redis_ops, "15m")[-1]
    live_feature_keys = set(snap) - _SNAPSHOT_METADATA_KEYS

    assert live_feature_keys == set(HTF_PARITY_FEATURE_KEYS), (
        "live HTF snapshot fields drifted from HTF_PARITY_FEATURE_KEYS — "
        f"live-only: {sorted(live_feature_keys - set(HTF_PARITY_FEATURE_KEYS))}, "
        f"parity-only: {sorted(set(HTF_PARITY_FEATURE_KEYS) - live_feature_keys)}"
    )


def test_hl_htf_feature_parity_rejects_unsupported_interval() -> None:
    builder = ResearchFeatureBuilder()
    try:
        builder.build_htf(_fixture(), "5m")
    except ValueError:
        pass
    else:
        raise AssertionError("build_htf must reject intervals outside HTF_PARITY_INTERVALS")
