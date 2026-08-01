"""HTF (15m/1h) research feature builder — C2 (Net-Edge Reset, story 258).

Research-only (§9). RESEARCH-001's ``ResearchFeatureBuilder`` (feature_builder.py)
covered only the 1m baseline; its own docstring flagged "HTF (5m/15m+) aggregation
parity" as a Phase-1 follow-up. This module closes that gap for 15m/1h: it aggregates
1m candles via ``market_data.candles.CandleAggregator`` — the SAME wall-clock
bucketing the live engine's ``OnlineFeatureEngine._on_candle`` uses — and, on every
closed bar of the target interval, advances the SAME per-interval TA family
(atr/ema9/ema20/ema21/vwap/adx/bb/range/vp) that
``OnlineFeatureEngine._advance_htf_ta`` runs, via the shared pure ``features.*``
primitives. Bit-identical parity with the live engine is proven by
``tests/unit/test_hl_htf_feature_parity.py``.

Split out of feature_builder.py as its own module (not a mixed-concern grab-bag) so
the 1m builder and the HTF builder each stay a single, separately-readable
responsibility — ``ResearchFeatureBuilder.build_htf`` is a thin delegate to
``build_htf`` below.

4h/1d HTF parity stays a follow-up (out of C2 scope); 5m is deliberately excluded
from HTF everywhere per ``features/online.py``'s ``_HTF_SNAPSHOT_INTERVALS``. Only
Candle events are consumed — HTF parity is scoped to candle-derived features
(micro/macro are a live-only "current state at write time" overlay, not something a
batch replay can meaningfully reproduce).
"""

from __future__ import annotations

from collections.abc import Iterable

from domain.events import Candle
from domain.types import Timeframe
from features.range_levels import (
    RANGE_MIN_BARS_DEFAULT,
    RANGE_WINDOW_BARS_DEFAULT,
    RollingRangeLevels,
)
from features.ta import (
    StreamingADX,
    StreamingATR,
    StreamingBBands,
    StreamingEMA,
    StreamingSMA,
    StreamingVWAP,
)
from features.volume_profile import (
    HVN_Z_DEFAULT,
    LVN_POC_FRACTION_DEFAULT,
    VALUE_AREA_PCT_DEFAULT,
    VOLUME_PROFILE_BINS_DEFAULT,
    VP_FEATURE_KEYS,
    RollingVolumeProfile,
    vp_feature_values,
)
from market_data.candles import CandleAggregator, ClosedBar

# Intervals this module supports. 15m/1h only — matches the C2 story's scope (4h/1d
# parity is a follow-up; 5m is deliberately excluded from HTF everywhere).
HTF_PARITY_INTERVALS: frozenset[str] = frozenset({"15m", "1h"})

# The generic-key HTF feature set build_htf computes AND the live engine's per-interval
# snapshot publishes (features/online.py::_write_htf_snapshot) — candle-derived TA/range/
# vp only. Micro/macro (spread_bps, funding_rate, ...) are a live-engine-only overlay of
# "current" book/macro state at write time, out of scope for a batch candle replay.
HTF_PARITY_FEATURE_KEYS: tuple[str, ...] = (
    "atr", "ema9", "ema20", "ema21", "vwap", "adx",
    "bb_upper", "bb_mid", "bb_lower",
    "volume", "rel_volume",
    "range_high", "range_low", "range_mid", "range_key_upper", "range_key_lower",
    "range_span_bps", "range_pct",
    *VP_FEATURE_KEYS,
    "mark_px",
)


def build_htf(
    events: Iterable[object],
    interval: str,
    *,
    range_window_bars: int = RANGE_WINDOW_BARS_DEFAULT,
    range_min_bars: int = RANGE_MIN_BARS_DEFAULT,
    volume_sma_window: int = 20,
    vp_bins: int = VOLUME_PROFILE_BINS_DEFAULT,
    vp_value_area_pct: float = VALUE_AREA_PCT_DEFAULT,
    vp_hvn_z: float = HVN_Z_DEFAULT,
    vp_lvn_poc_fraction: float = LVN_POC_FRACTION_DEFAULT,
) -> list[dict]:
    """Batch HTF (15m/1h) parity path — one snapshot per CLOSED `interval` bar.

    Fresh aggregator/TA state per call — safe to call once per interval on the same
    event stream. Raises ``ValueError`` for an interval outside HTF_PARITY_INTERVALS.
    """
    if interval not in HTF_PARITY_INTERVALS:
        raise ValueError(
            f"build_htf interval {interval!r} not in {sorted(HTF_PARITY_INTERVALS)}"
        )
    agg: dict[str, CandleAggregator] = {}
    ta: dict[str, dict] = {}
    prev_close: dict[str, float] = {}
    snapshots: list[dict] = []
    for event in events:
        if not isinstance(event, Candle) or event.timeframe != Timeframe.M1:
            continue
        symbol = event.market
        aggregator = agg.setdefault(symbol, CandleAggregator())
        for bar in aggregator.on_1m_close(event):
            if bar.timeframe != interval:
                continue
            indicators = ta.setdefault(
                symbol,
                _new_htf_ta(
                    range_window_bars=range_window_bars,
                    range_min_bars=range_min_bars,
                    volume_sma_window=volume_sma_window,
                    vp_bins=vp_bins,
                    vp_value_area_pct=vp_value_area_pct,
                    vp_hvn_z=vp_hvn_z,
                    vp_lvn_poc_fraction=vp_lvn_poc_fraction,
                ),
            )
            snapshots.append(_htf_snapshot(symbol, bar, indicators, prev_close.get(symbol)))
            prev_close[symbol] = bar.close
    return snapshots


def _new_htf_ta(
    *,
    range_window_bars: int,
    range_min_bars: int,
    volume_sma_window: int,
    vp_bins: int,
    vp_value_area_pct: float,
    vp_hvn_z: float,
    vp_lvn_poc_fraction: float,
) -> dict:
    """A fresh per-interval indicator set — identical construction to
    ``ResearchFeatureBuilder._get_ta`` (and to ``OnlineFeatureEngine._get_ta``'s HTF
    branch): atr/ema9/ema20/ema21/vwap/adx/bb/vol_sma/range/vp, all built from the
    SAME pure ``features.*`` primitives with the SAME constructor args, so per-bar
    outputs are parity-proven against the live engine bar-for-bar."""
    return {
        "atr": StreamingATR(14),
        "ema9": StreamingEMA(9),
        "ema20": StreamingEMA(20),
        "ema21": StreamingEMA(21),
        "vwap": StreamingVWAP(),
        "adx": StreamingADX(14),
        "bb": StreamingBBands(20),
        "vol_sma": StreamingSMA(volume_sma_window),
        "range": RollingRangeLevels(range_window_bars, range_min_bars),
        "vp": RollingVolumeProfile(
            range_window_bars,
            range_min_bars,
            bins=vp_bins,
            value_area_pct=vp_value_area_pct,
            hvn_z=vp_hvn_z,
            lvn_poc_fraction=vp_lvn_poc_fraction,
        ),
    }


def _htf_snapshot(symbol: str, bar: ClosedBar, ta: dict, prev_close: float | None) -> dict:
    """One HTF bar-close snapshot — mirrors ``OnlineFeatureEngine._advance_htf_ta``
    + ``_write_htf_snapshot``'s generic-key TA/range/vp fields (no tf suffix)."""
    atr = ta["atr"].update(bar.high, bar.low, prev_close)
    ema9 = ta["ema9"].update(bar.close)
    ema20 = ta["ema20"].update(bar.close)
    ema21 = ta["ema21"].update(bar.close)
    vwap = ta["vwap"].update(bar.close, bar.volume)
    adx = ta["adx"].update(bar.high, bar.low, prev_close)
    bb = ta["bb"].update(bar.close)
    sma = ta["vol_sma"].update(bar.volume)
    levels = ta["range"].update(bar.high, bar.low)
    vp = ta["vp"].update(bar.high, bar.low, bar.volume)

    snap: dict = {
        "symbol": symbol,
        "interval": bar.timeframe,
        "mark_px": bar.close,
        "atr": atr,
        "ema9": ema9,
        "ema20": ema20,
        "ema21": ema21,
        "vwap": vwap,
        "adx": adx,
        "bb_upper": bb[0] if bb is not None else None,
        "bb_mid": bb[1] if bb is not None else None,
        "bb_lower": bb[2] if bb is not None else None,
        "volume": bar.volume,
        "rel_volume": (bar.volume / sma) if sma else None,
        "range_high": None,
        "range_low": None,
        "range_mid": None,
        "range_key_upper": None,
        "range_key_lower": None,
        "range_span_bps": None,
        "range_pct": None,
        **vp_feature_values(vp),
    }
    if levels is not None:
        snap.update(
            {
                "range_high": levels.high,
                "range_low": levels.low,
                "range_mid": levels.mid,
                "range_key_upper": levels.key_upper,
                "range_key_lower": levels.key_lower,
                "range_span_bps": levels.span_bps,
                "range_pct": levels.pct(bar.close),
            }
        )
    return snap
