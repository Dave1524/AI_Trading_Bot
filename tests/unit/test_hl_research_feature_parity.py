"""Live≡research feature-parity gate — RESEARCH-001 Phase 0 (the headline).

Replays one shared fixture through BOTH the live ``OnlineFeatureEngine`` and the
research ``ResearchFeatureBuilder`` and asserts the per-1m-bar-close snapshots are
identical across the shared feature set (1m TA + microstructure + macro), excluding the
wall-clock ``updated_ts_ms``. This is the train-serve-skew guard the whole epic rests on
— any divergence is a Phase-0 failure, not a tolerance to widen.

A second test proves S0 + builder together recover serve-identical features from a
contaminated (flood-duplicated) archive via ``condition_events``.

Named ``test_hl_*`` so the ``make test-hl`` ``-k "test_hl"`` gate collects it.
"""

from __future__ import annotations

from domain.events import OI, Candle, L2Book
from domain.types import Timeframe
from features.online import OnlineFeatureEngine
from research.clean_candle_source import condition_events
from research.feature_builder import PARITY_FEATURE_KEYS, ResearchFeatureBuilder

# Small range warmup so range_* + all TA go non-None within the fixture, making parity
# cover real computed values (not just None==None). Both sides MUST share these kwargs.
_RANGE_WINDOW = 20
_RANGE_MIN = 5
_N_BARS = 30
_BAR_MS = 60_000


def _candle(i: int) -> Candle:
    """Deterministic, varied 1m OHLCV at ts = i * 60s."""
    close = 100.0 + (i % 7) - 3.0 + i * 0.1
    return Candle(
        exchange_ts=i * _BAR_MS,
        market="BTC",
        timeframe=Timeframe.M1,
        open=close - 0.2,
        high=close + 0.5 + (i % 3) * 0.2,
        low=close - 0.5 - (i % 4) * 0.15,
        close=close,
        volume=10.0 + (i % 5) * 2.0,
        trades=5 + i % 4,
    )


def _l2(i: int) -> L2Book:
    """L2 snapshot just before bar i so its microstructure lands in bar i's snapshot."""
    skew = (i % 5) * 0.3
    return L2Book(
        exchange_ts=i * _BAR_MS - 1,
        market="BTC",
        bids=[[99.9, 3.0 + skew], [99.8, 2.0]],
        asks=[[100.1, 3.0 - skew * 0.5], [100.2, 2.0]],
    )


def _oi(i: int) -> OI:
    return OI(
        exchange_ts=i * _BAR_MS - 1,
        market="BTC",
        open_interest=1_000_000.0 + i * 1_000.0,
        funding_rate=0.0001 + i * 1e-6,
        mark_px=100.0 + i * 0.1,
        oracle_px=100.0 + i * 0.1,
    )


def _fixture() -> list[Candle | L2Book | OI]:
    """One clean event stream: 30 1m candles, L2 every 3rd bar, OI from bar 10 on."""
    events: list[Candle | L2Book | OI] = []
    for i in range(_N_BARS):
        if i % 3 == 0:
            events.append(_l2(i))
        if i >= 10:
            events.append(_oi(i))
        events.append(_candle(i))
    events.sort(key=lambda e: e.exchange_ts)
    return events


def _flood(events: list[Candle | L2Book | OI]) -> list[Candle | L2Book | OI]:
    """Contaminate the stream: re-deliver each candle 1–3× at its ts, last == original."""
    out: list[Candle | L2Book | OI] = []
    for event in events:
        if not isinstance(event, Candle):
            out.append(event)
            continue
        repeats = 1 + event.exchange_ts // _BAR_MS % 3
        for r in range(repeats - 1):
            out.append(event.model_copy(update={"close": event.close - 0.3 + r * 0.1}))
        out.append(event)  # final close-time record wins
    return out


def _engine_snapshots(redis_ops) -> list[dict]:
    engine = OnlineFeatureEngine(redis_ops, range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN)
    snaps: list[dict] = []
    for event in _fixture():
        engine.on_event(event)
        if isinstance(event, Candle):
            snaps.append(engine.get_snapshot("BTC"))
    return snaps


def _assert_parity(engine_snaps: list[dict], builder_snaps: list[dict]) -> None:
    assert len(engine_snaps) == len(builder_snaps) == _N_BARS
    for idx, (eng, bld) in enumerate(zip(engine_snaps, builder_snaps)):
        for key in PARITY_FEATURE_KEYS:
            ev, bv = eng[key], bld[key]
            assert ev == bv or (ev is None and bv is None), (
                f"parity drift at bar {idx}, key {key!r}: engine={ev!r} builder={bv!r}"
            )


def test_hl_research_feature_parity_clean_stream(redis_ops) -> None:
    """The headline: builder snapshots == live engine snapshots on the shared key set."""
    engine_snaps = _engine_snapshots(redis_ops)
    builder = ResearchFeatureBuilder(range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN)
    builder_snaps = builder.build(_fixture())
    _assert_parity(engine_snaps, builder_snaps)


def test_hl_research_feature_parity_covers_non_null_features(redis_ops) -> None:
    """Guard against a vacuous None==None pass — the fixture must warm real features."""
    builder = ResearchFeatureBuilder(range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN)
    last = builder.build(_fixture())[-1]
    for key in ("atr_1m", "ema9_1m", "adx_1m", "range_high", "vp_poc", "l2_imbalance", "open_interest"):
        assert last[key] is not None, f"{key} never warmed — parity would be vacuous"


def test_hl_research_feature_parity_survives_flood_via_conditioning(redis_ops) -> None:
    """S0 + builder recover serve-identical features from a flood-contaminated archive."""
    engine_snaps = _engine_snapshots(redis_ops)  # engine on the CLEAN stream
    builder = ResearchFeatureBuilder(range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN)
    builder_snaps = builder.build(condition_events(_flood(_fixture())))
    _assert_parity(engine_snaps, builder_snaps)


def test_hl_research_builder_emits_one_snapshot_per_bar() -> None:
    builder = ResearchFeatureBuilder(range_window_bars=_RANGE_WINDOW, range_min_bars=_RANGE_MIN)
    assert len(builder.build(_fixture())) == _N_BARS
