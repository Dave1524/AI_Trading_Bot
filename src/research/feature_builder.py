"""Research feature builder — RESEARCH-001 Phase 0 parity contract.

Research-only (§9). Computes per-1m-bar feature snapshots by calling the SAME pure
primitives the live ``OnlineFeatureEngine`` uses (``features.ta`` /
``features.microstructure`` / ``features.range_levels``), so a feature matrix built here
is serve-identical to what the live engine publishes — the train-serve-skew guard proven
by ``tests/unit/test_hl_research_feature_parity.py``.

Why a separate builder instead of driving the live engine: later phases (S1) run this
same builder on dollar / trade-imbalance bars, which the 1m-hardwired engine cannot
consume. Phase 0 is the 1m time-bar baseline; HTF (15m/1h) parity is
``research.htf_feature_builder`` (C2, Net-Edge Reset story 258) — ``build_htf`` below
is a thin delegate to it, kept as a method here so callers have one builder object.
Input is assumed deduped — compose ``condition_events(...)`` upstream.
"""

from __future__ import annotations

from collections.abc import Iterable

from domain.events import OI, Candle, L2Book
from domain.types import Timeframe
from features.microstructure import depth_at_bps, l2_imbalance, ofi, spread_bps
from features.range_levels import (
    RANGE_MIN_BARS_DEFAULT,
    RANGE_WINDOW_BARS_DEFAULT,
    RangeLevels,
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
from market_data.orderbook import OrderBook
from research.htf_feature_builder import HTF_PARITY_FEATURE_KEYS, HTF_PARITY_INTERVALS
from research.htf_feature_builder import build_htf as _build_htf

# Re-exported for callers that imported these from feature_builder pre-split.
__all__ = [
    "HTF_PARITY_FEATURE_KEYS",
    "HTF_PARITY_INTERVALS",
    "PARITY_FEATURE_KEYS",
    "ResearchFeatureBuilder",
]

# The feature set the builder computes AND the live engine publishes for a 1m bar — the
# parity contract's shared keys (1m TA + microstructure + macro). HTF (15m/1h+) keys are
# covered separately by research.htf_feature_builder.HTF_PARITY_FEATURE_KEYS.
PARITY_FEATURE_KEYS: tuple[str, ...] = (
    "atr_1m", "ema9_1m", "ema20_1m", "ema21_1m", "vwap_1m", "adx_1m",
    "bb_upper_1m", "bb_mid_1m", "bb_lower_1m",
    "volume_1m", "rel_volume_1m",
    "range_high", "range_low", "range_mid", "range_key_upper", "range_key_lower",
    "range_span_bps", "range_pct",
    *VP_FEATURE_KEYS,
    "spread_bps", "l2_imbalance", "ofi", "depth_bid_50bps", "depth_ask_50bps",
    "funding_rate", "open_interest", "mark_px", "oracle_px",
)


class ResearchFeatureBuilder:
    """Batch feature builder mirroring the live engine's 1m bar-close path (no Redis).

    ``build`` returns one snapshot per 1m bar close, in order. Microstructure (L2Book) and
    macro (OI) events update per-symbol state and are reflected in the next bar-close
    snapshot — identical to ``OnlineFeatureEngine.get_snapshot`` over the shared keys.
    """

    def __init__(
        self,
        *,
        range_window_bars: int = RANGE_WINDOW_BARS_DEFAULT,
        range_min_bars: int = RANGE_MIN_BARS_DEFAULT,
        volume_sma_window: int = 20,
        vp_bins: int = VOLUME_PROFILE_BINS_DEFAULT,
        vp_value_area_pct: float = VALUE_AREA_PCT_DEFAULT,
        vp_hvn_z: float = HVN_Z_DEFAULT,
        vp_lvn_poc_fraction: float = LVN_POC_FRACTION_DEFAULT,
    ) -> None:
        self._range_window_bars = range_window_bars
        self._range_min_bars = range_min_bars
        self._volume_sma_window = volume_sma_window
        self._vp_bins = vp_bins
        self._vp_value_area_pct = vp_value_area_pct
        self._vp_hvn_z = vp_hvn_z
        self._vp_lvn_poc_fraction = vp_lvn_poc_fraction
        self._ta: dict[str, dict] = {}
        self._book: dict[str, OrderBook] = {}
        self._prev_close: dict[str, float] = {}
        self._ta_vals: dict[str, dict] = {}
        self._micro: dict[str, dict] = {}
        self._macro: dict[str, dict] = {}

    def build(self, events: Iterable[object]) -> list[dict]:
        """Process a CLEAN (deduped) event stream; return per-1m-bar-close snapshots."""
        snapshots: list[dict] = []
        for event in events:
            if isinstance(event, Candle):
                snapshot = self._on_candle(event)
                if snapshot is not None:
                    snapshots.append(snapshot)
            elif isinstance(event, L2Book):
                self._on_l2book(event)
            elif isinstance(event, OI):
                self._on_oi(event)
        return snapshots

    def build_htf(self, events: Iterable[object], interval: str) -> list[dict]:
        """C2: batch HTF (15m/1h) parity path — one snapshot per CLOSED `interval` bar.

        Thin delegate to ``research.htf_feature_builder.build_htf``, passing this
        instance's TA config through so the HTF indicator family is constructed with
        the SAME kwargs as the 1m path. See that module for the full contract; kept
        as a method here so callers use one builder object for both 1m and HTF.
        """
        return _build_htf(
            events,
            interval,
            range_window_bars=self._range_window_bars,
            range_min_bars=self._range_min_bars,
            volume_sma_window=self._volume_sma_window,
            vp_bins=self._vp_bins,
            vp_value_area_pct=self._vp_value_area_pct,
            vp_hvn_z=self._vp_hvn_z,
            vp_lvn_poc_fraction=self._vp_lvn_poc_fraction,
        )

    def _on_candle(self, event: Candle) -> dict | None:
        if event.timeframe != Timeframe.M1:
            return None
        symbol = event.market
        ta = self._get_ta(symbol)
        vals = self._compute_ta_vals(ta, event, self._prev_close.get(symbol))
        self._prev_close[symbol] = event.close
        self._ta_vals.setdefault(symbol, {}).update(vals)
        return self._snapshot(symbol)

    def _compute_ta_vals(self, ta: dict, event: Candle, prev_close: float | None) -> dict:
        """One value per 1m feature — each indicator advanced exactly once (engine parity)."""
        bb = ta["bb"].update(event.close)
        sma = ta["vol_sma"].update(event.volume)
        vals: dict = {
            "atr_1m": ta["atr"].update(event.high, event.low, prev_close),
            "ema9_1m": ta["ema9"].update(event.close),
            "ema20_1m": ta["ema20"].update(event.close),
            "ema21_1m": ta["ema21"].update(event.close),
            "vwap_1m": ta["vwap"].update(event.close, event.volume),
            "adx_1m": ta["adx"].update(event.high, event.low, prev_close),
            "bb_upper_1m": bb[0] if bb is not None else None,
            "bb_mid_1m": bb[1] if bb is not None else None,
            "bb_lower_1m": bb[2] if bb is not None else None,
            "volume_1m": event.volume,
            "rel_volume_1m": (event.volume / sma) if sma else None,
        }
        vals.update(self._range_vals(ta["range"].update(event.high, event.low), event.close))
        vals.update(vp_feature_values(ta["vp"].update(event.high, event.low, event.volume)))
        return vals

    @staticmethod
    def _range_vals(levels: RangeLevels | None, close: float) -> dict:
        if levels is None:
            return {}
        return {
            "range_high": levels.high,
            "range_low": levels.low,
            "range_mid": levels.mid,
            "range_key_upper": levels.key_upper,
            "range_key_lower": levels.key_lower,
            "range_span_bps": levels.span_bps,
            "range_pct": levels.pct(close),
        }

    def _on_l2book(self, event: L2Book) -> None:
        symbol = event.market
        book = self._book.setdefault(symbol, OrderBook())
        book.update(event)
        bid = book.best_bid()
        ask = book.best_ask()
        if bid is None or ask is None:
            return
        mid = (bid + ask) / 2.0
        self._micro[symbol] = {
            "spread_bps": spread_bps(bid, ask),
            "l2_imbalance": l2_imbalance(book.bids, book.asks),
            "ofi": ofi(book.prev_bids, book.prev_asks, book.bids, book.asks),
            "depth_bid_50bps": depth_at_bps(book.bids, mid, 50.0),
            "depth_ask_50bps": depth_at_bps(book.asks, mid, 50.0),
        }

    def _on_oi(self, event: OI) -> None:
        self._macro.setdefault(event.market, {}).update(
            {
                "funding_rate": event.funding_rate,
                "open_interest": event.open_interest,
                "mark_px": event.mark_px,
                "oracle_px": event.oracle_px,
            }
        )

    def _get_ta(self, symbol: str) -> dict:
        """The 1m indicator set — identical to ``OnlineFeatureEngine._get_ta`` for 1m."""
        if symbol not in self._ta:
            self._ta[symbol] = {
                "atr": StreamingATR(14),
                "ema9": StreamingEMA(9),
                "ema20": StreamingEMA(20),
                "ema21": StreamingEMA(21),
                "vwap": StreamingVWAP(),
                "adx": StreamingADX(14),
                "bb": StreamingBBands(20),
                "vol_sma": StreamingSMA(self._volume_sma_window),
                "range": RollingRangeLevels(self._range_window_bars, self._range_min_bars),
                "vp": RollingVolumeProfile(
                    self._range_window_bars,
                    self._range_min_bars,
                    bins=self._vp_bins,
                    value_area_pct=self._vp_value_area_pct,
                    hvn_z=self._vp_hvn_z,
                    lvn_poc_fraction=self._vp_lvn_poc_fraction,
                ),
            }
        return self._ta[symbol]

    def _snapshot(self, symbol: str) -> dict:
        """Merge TA + micro + macro over a None base — mirrors engine ``get_snapshot``."""
        snapshot: dict = dict.fromkeys(PARITY_FEATURE_KEYS)
        snapshot["symbol"] = symbol
        snapshot.update(self._ta_vals.get(symbol, {}))
        snapshot.update(self._micro.get(symbol, {}))
        snapshot.update(self._macro.get(symbol, {}))
        return snapshot
