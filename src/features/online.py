"""OnlineFeatureEngine: dispatches domain events to streaming feature computers.

Synchronous (no asyncio). Designed to be called from a single thread —
e.g. HLDataPipelineAgent WS callback or backtest replay.

Features are persisted to Redis as a JSON string at hl:features:{symbol}:latest
after each 1m/5m/15m bar close, after each OI event, and after each L2Book update.
"""

from __future__ import annotations

import json
import time

from domain.events import Candle, L2Book, OI, Trade
from domain.types import Timeframe
from features.microstructure import depth_at_bps, l2_imbalance, ofi, spread_bps
from features.range_levels import RANGE_MIN_BARS_DEFAULT, RANGE_WINDOW_BARS_DEFAULT, RollingRangeLevels
from features.ta import StreamingADX, StreamingATR, StreamingBBands, StreamingEMA, StreamingSMA, StreamingVWAP
from features.volume_profile import (
    HVN_Z_DEFAULT,
    LVN_POC_FRACTION_DEFAULT,
    VALUE_AREA_PCT_DEFAULT,
    VOLUME_PROFILE_BINS_DEFAULT,
    RollingVolumeProfile,
    VolumeProfileLevels,
    vp_feature_values,
)
from market_data.candles import CandleAggregator, ClosedBar
from market_data.orderbook import OrderBook
from redis_layer.keys import hl_closed_candles, hl_features, hl_features_interval
from redis_layer.operations import RedisOperations

_CLOSED_CANDLES_MAXLEN = 500

# Intervals that receive a per-interval snapshot (generic-key) on bar close.
# 5m is excluded: no HTF strategy targets 5m in the current roadmap.
# 1d included: A3 GO candidates (hl_range_reversion, hl_v_reversal) run at 1d.
_HTF_SNAPSHOT_INTERVALS: frozenset[str] = frozenset({"15m", "1h", "4h", "1d"})


class OnlineFeatureEngine:
    """Computes and publishes streaming features for each symbol.

    Dispatch table:
      Candle (M1)  → CandleAggregator → bar-close TA update → Redis write
      L2Book       → OrderBook update → microstructure update → Redis write
      OI           → macro state update → Redis write
      Trade        → ignored (reserved for future tick features)
    """

    def __init__(
        self,
        redis_ops: RedisOperations,
        *,
        range_window_bars: int = RANGE_WINDOW_BARS_DEFAULT,
        range_min_bars: int = RANGE_MIN_BARS_DEFAULT,
        volume_sma_window: int = 20,
        vp_bins: int = VOLUME_PROFILE_BINS_DEFAULT,
        vp_value_area_pct: float = VALUE_AREA_PCT_DEFAULT,
        vp_hvn_z: float = HVN_Z_DEFAULT,
        vp_lvn_poc_fraction: float = LVN_POC_FRACTION_DEFAULT,
    ) -> None:
        self._redis_ops = redis_ops
        self._range_window_bars = range_window_bars
        self._range_min_bars = range_min_bars
        self._volume_sma_window = volume_sma_window
        # The volume profile shares the range window/warmup so both families of
        # structural levels describe the same bars and warm on the same close.
        self._vp_bins = vp_bins
        self._vp_value_area_pct = vp_value_area_pct
        self._vp_hvn_z = vp_hvn_z
        self._vp_lvn_poc_fraction = vp_lvn_poc_fraction
        # Per-symbol aggregators and order books
        self._agg: dict[str, CandleAggregator] = {}
        self._book: dict[str, OrderBook] = {}
        # TA state: (symbol, tf) → {atr, ema9, ema20, ema21, [vwap, adx, bb, vol_sma, range]}
        self._ta: dict[tuple[str, str], dict] = {}
        # Previous close per (symbol, tf) for ATR/ADX True Range computation
        self._prev_close: dict[tuple[str, str], float] = {}
        # Cached feature values written on updates
        self._ta_vals: dict[str, dict] = {}
        self._micro: dict[str, dict] = {}
        self._macro: dict[str, dict] = {}
        # Last known non-empty L2 snapshot per symbol for paper execution at bar-close
        self._last_l2_snapshot: dict[str, dict] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def on_event(self, event: object) -> None:
        """Dispatch a domain event to the appropriate handler."""
        if isinstance(event, Candle):
            self._on_candle(event)
        elif isinstance(event, L2Book):
            self._on_l2book(event)
        elif isinstance(event, OI):
            self._on_oi(event)
        # Trade events ignored for now

    def get_snapshot(self, symbol: str) -> dict:
        """Return the current feature snapshot for a symbol.

        All keys from FEATURE_NAMES are present; value is None when not yet
        computed (e.g. during TA warmup).
        """
        snapshot: dict = {
            # 1m TA
            "atr_1m": None,
            "ema9_1m": None,
            "ema20_1m": None,
            "ema21_1m": None,
            "vwap_1m": None,
            "adx_1m": None,
            "bb_upper_1m": None,
            "bb_mid_1m": None,
            "bb_lower_1m": None,
            # 5m TA
            "atr_5m": None,
            "ema9_5m": None,
            "ema20_5m": None,
            "ema21_5m": None,
            # 15m TA
            "atr_15m": None,
            "ema9_15m": None,
            "ema20_15m": None,
            "ema21_15m": None,
            "adx_15m": None,  # HTF regime ADX (HL-PR-06): the regime gate reads this
            # Microstructure
            "spread_bps": None,
            "l2_imbalance": None,
            "ofi": None,
            "depth_bid_50bps": None,
            "depth_ask_50bps": None,
            # Macro
            "funding_rate": None,
            "open_interest": None,
            "mark_px": None,
            "oracle_px": None,
            # Funding-history feed (B2 carry sleeve) — absent until the slow poll runs
            "predicted_funding_rate": None,
            "cumulative_funding": None,
            "funding_interval_count": None,
            # Metadata
            "symbol": symbol,
            "updated_ts_ms": int(time.time() * 1000),
            # Volume
            "volume_1m": None,
            "rel_volume_1m": None,
            # Structural range (DoopieCash 5 levels)
            "range_high": None,
            "range_low": None,
            "range_mid": None,
            "range_key_upper": None,
            "range_key_lower": None,
            "range_pct": None,
            "range_span_bps": None,
            # Volume profile (market-profile structural levels)
            "vp_poc": None,
            "vp_vah": None,
            "vp_val": None,
            "vp_lvn_above": None,
            "vp_lvn_below": None,
            "vp_hvn_above": None,
            "vp_hvn_below": None,
        }
        if symbol in self._ta_vals:
            snapshot.update(self._ta_vals[symbol])
        if symbol in self._micro:
            snapshot.update(self._micro[symbol])
        if symbol in self._macro:
            snapshot.update(self._macro[symbol])
        return snapshot

    def get_l2_snapshot(self, symbol: str) -> dict | None:
        """Return current L2 book for paper execution: {\"bids\": [[px, sz], ...], \"asks\": ...}.

        Returns the last known non-empty snapshot if the current book is empty (e.g. between
        L2Book messages at bar-close time or during reconnect gaps).  Returns None only when
        no L2Book has ever been received for this symbol.
        """
        book = self._book.get(symbol)
        if book is not None and book.bids and book.asks:
            snapshot = {"bids": list(book.bids), "asks": list(book.asks)}
            self._last_l2_snapshot[symbol] = snapshot
            return snapshot
        return self._last_l2_snapshot.get(symbol)

    # ------------------------------------------------------------------
    # Internal handlers
    # ------------------------------------------------------------------

    def _on_candle(self, event: Candle) -> None:
        """Handle 1m candles only; derive higher-timeframe bars via aggregator."""
        if event.timeframe != Timeframe.M1:
            return

        symbol = event.market
        if symbol not in self._agg:
            self._agg[symbol] = CandleAggregator()

        agg = self._agg[symbol]
        closed_bars = agg.on_1m_close(event)
        for bar in closed_bars:
            self._on_bar_close(symbol, bar)

        # Persist the forming 5m/15m/1h bars so the chart tracks the live price
        # instead of lagging until each bucket closes. Chart-write only: these
        # partial bars are NOT routed through _on_bar_close, so TA indicators
        # advance solely on true bar closes.
        for partial in agg.current_partial_bars():
            self._write_closed_candle(symbol, partial)

    def _on_bar_close(self, symbol: str, bar: ClosedBar) -> None:
        """Update TA indicators for the closed bar's timeframe and write snapshot."""
        tf = bar.timeframe
        ta = self._get_ta(symbol, tf)
        prev_close = self._prev_close.get((symbol, tf))

        vals: dict = {}
        vals[f"atr_{tf}"] = ta["atr"].update(bar.high, bar.low, prev_close)
        vals[f"ema9_{tf}"] = ta["ema9"].update(bar.close)
        vals[f"ema20_{tf}"] = ta["ema20"].update(bar.close)
        vals[f"ema21_{tf}"] = ta["ema21"].update(bar.close)

        if tf == "1m":
            vals["vwap_1m"] = ta["vwap"].update(bar.close, bar.volume)
            vals["adx_1m"] = ta["adx"].update(bar.high, bar.low, prev_close)
            bb = ta["bb"].update(bar.close)
            vals["bb_upper_1m"] = bb[0] if bb is not None else None
            vals["bb_mid_1m"] = bb[1] if bb is not None else None
            vals["bb_lower_1m"] = bb[2] if bb is not None else None
            # Volume features
            vals["volume_1m"] = bar.volume
            sma = ta["vol_sma"].update(bar.volume)
            vals["rel_volume_1m"] = (bar.volume / sma) if sma else None
            # Structural range (DoopieCash 5 levels)
            levels = ta["range"].update(bar.high, bar.low)
            if levels is not None:
                vals["range_high"] = levels.high
                vals["range_low"] = levels.low
                vals["range_mid"] = levels.mid
                vals["range_key_upper"] = levels.key_upper
                vals["range_key_lower"] = levels.key_lower
                vals["range_span_bps"] = levels.span_bps
                vals["range_pct"] = levels.pct(bar.close)
            # Volume-weighted structural levels (POC / value area / volume nodes)
            vals.update(vp_feature_values(ta["vp"].update(bar.high, bar.low, bar.volume)))

        elif tf in _HTF_SNAPSHOT_INTERVALS:
            self._advance_htf_ta(symbol, tf, bar, ta, prev_close, vals)

        self._prev_close[(symbol, tf)] = bar.close

        if symbol not in self._ta_vals:
            self._ta_vals[symbol] = {}
        self._ta_vals[symbol].update(vals)

        self._write_closed_candle(symbol, bar)
        self._write_snapshot(symbol)

    def _advance_htf_ta(
        self, symbol: str, tf: str, bar: ClosedBar, ta: dict,
        prev_close: float | None, vals: dict,
    ) -> None:
        """Advance the full HTF indicator set and publish a per-interval snapshot.

        Values use GENERIC keys (no tf suffix) so HTF strategies read the same key
        names regardless of which interval they are bound to. Shared by the live
        bar-close path (_on_bar_close) and the startup warmup path (warmup_htf_bar).
        """
        vwap = ta["vwap"].update(bar.close, bar.volume)
        adx = ta["adx"].update(bar.high, bar.low, prev_close)
        # Surface the HTF ADX into the 1m snapshot under a generic adx_{tf} key (mirrors
        # atr_{tf} above) so the regime gate can read adx_15m — the HL-PR-06 fix: regime
        # is an HTF concept, not a 1m one. None during HTF ADX warmup.
        vals[f"adx_{tf}"] = adx
        bb = ta["bb"].update(bar.close)
        sma = ta["vol_sma"].update(bar.volume)
        levels = ta["range"].update(bar.high, bar.low)
        vp = ta["vp"].update(bar.high, bar.low, bar.volume)
        self._write_htf_snapshot(
            symbol, tf, bar,
            atr=vals[f"atr_{tf}"],
            ema9=vals[f"ema9_{tf}"],
            ema20=vals[f"ema20_{tf}"],
            ema21=vals[f"ema21_{tf}"],
            vwap=vwap,
            adx=adx,
            bb=bb,
            sma=sma,
            levels=levels,
            vp=vp,
        )

    def warmup_htf_bar(self, symbol: str, bar: ClosedBar) -> None:
        """Replay one ALREADY-CLOSED HTF bar through the per-interval warmup path.

        Startup-only warmup seam (HTF re-basing epic): the bar is already an HTF
        ClosedBar at its own interval, so it bypasses the 1m CandleAggregator and
        feeds the per-interval TA + closed-candle + per-interval snapshot directly.

        Crucially this does NOT write the 1m snapshot (hl:features:{sym}:latest),
        publish bar-close pub/sub, drive the clock-skew gate, or touch the stream /
        raw writers — those belong to the live feed. It only warms HTF TA and
        persists the seeded history so the 1d strategies can compute on the next
        LIVE close. Non-HTF intervals are ignored (no warmup target).
        """
        tf = bar.timeframe
        if tf not in _HTF_SNAPSHOT_INTERVALS:
            return
        ta = self._get_ta(symbol, tf)
        prev_close = self._prev_close.get((symbol, tf))

        vals: dict = {}
        vals[f"atr_{tf}"] = ta["atr"].update(bar.high, bar.low, prev_close)
        vals[f"ema9_{tf}"] = ta["ema9"].update(bar.close)
        vals[f"ema20_{tf}"] = ta["ema20"].update(bar.close)
        vals[f"ema21_{tf}"] = ta["ema21"].update(bar.close)

        self._advance_htf_ta(symbol, tf, bar, ta, prev_close, vals)
        self._prev_close[(symbol, tf)] = bar.close
        self._write_closed_candle(symbol, bar)

    def _on_l2book(self, event: L2Book) -> None:
        """Update order book and microstructure features, then write snapshot."""
        symbol = event.market
        if symbol not in self._book:
            self._book[symbol] = OrderBook()

        book = self._book[symbol]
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
        self._write_snapshot(symbol)

    def _on_oi(self, event: OI) -> None:
        """Update macro state from activeAssetCtx event and write snapshot.

        Uses update (not assignment) so the slow funding-history feed
        (set_funding) is not clobbered by the high-rate OI events.
        """
        symbol = event.market
        self._macro.setdefault(symbol, {}).update(
            {
                "funding_rate": event.funding_rate,
                "open_interest": event.open_interest,
                "mark_px": event.mark_px,
                "oracle_px": event.oracle_px,
            }
        )
        self._write_snapshot(symbol)

    def set_funding(
        self,
        symbol: str,
        *,
        predicted_funding_rate: float | None,
        cumulative_funding: float | None,
        funding_interval_count: int | None,
    ) -> None:
        """Surface the funding-history feed (B2) into the macro snapshot.

        Called by the data pipeline's slow funding poll (FundingFeed). Updates
        the per-symbol macro state and republishes the snapshot so strategies
        read predicted/cumulative funding as generic feature keys. Failure-safe:
        absent values stay None and no strategy errors.
        """
        self._macro.setdefault(symbol, {}).update(
            {
                "predicted_funding_rate": predicted_funding_rate,
                "cumulative_funding": cumulative_funding,
                "funding_interval_count": funding_interval_count,
            }
        )
        self._write_snapshot(symbol)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_ta(self, symbol: str, tf: str) -> dict:
        """Return (creating if needed) the TA indicator dict for (symbol, tf).

        1m and all HTF snapshot intervals get the full set (adx/bb/vwap/vol_sma/range)
        so that per-interval snapshots carry the same feature keys as the 1m snapshot.
        5m keeps the minimal set (atr + emas) — no 5m HTF strategies are planned.
        """
        key = (symbol, tf)
        if key not in self._ta:
            indicators: dict = {
                "atr": StreamingATR(14),
                "ema9": StreamingEMA(9),
                "ema20": StreamingEMA(20),
                "ema21": StreamingEMA(21),
            }
            if tf == "1m" or tf in _HTF_SNAPSHOT_INTERVALS:
                indicators["vwap"] = StreamingVWAP()
                indicators["adx"] = StreamingADX(14)
                indicators["bb"] = StreamingBBands(20)
                indicators["vol_sma"] = StreamingSMA(self._volume_sma_window)
                indicators["range"] = RollingRangeLevels(self._range_window_bars, self._range_min_bars)
                indicators["vp"] = RollingVolumeProfile(
                    self._range_window_bars,
                    self._range_min_bars,
                    bins=self._vp_bins,
                    value_area_pct=self._vp_value_area_pct,
                    hvn_z=self._vp_hvn_z,
                    lvn_poc_fraction=self._vp_lvn_poc_fraction,
                )
            self._ta[key] = indicators
        return self._ta[key]

    def _write_htf_snapshot(
        self,
        symbol: str,
        tf: str,
        bar: ClosedBar,
        *,
        atr: float | None,
        ema9: float | None,
        ema20: float | None,
        ema21: float | None,
        vwap: float | None,
        adx: float | None,
        bb: tuple | None,
        sma: float | None,
        levels: object,
        vp: VolumeProfileLevels | None,
    ) -> None:
        """Publish a generic-key per-interval snapshot on an HTF bar close.

        Key schema: hl:features:{symbol}:{interval}:latest (via hl_features_interval).
        Uses generic names (adx, atr, range_*) so HTF strategies read the same keys
        regardless of interval — symmetric with how a 1m strategy reads adx_1m.
        The 1m snapshot at hl_features() is NOT written here; it remains unchanged.
        """
        snap: dict = {
            "symbol": symbol,
            "interval": tf,
            "updated_ts_ms": bar.open_ts_ms,
            # The bar close is the natural HTF "mark" — strategies that accumulate one
            # close per bar window (ewmac, v_reversal) read mark_px/oracle_px, so the
            # snapshot must carry the bar close. Live macro mark_px (merged below) wins
            # when present; during startup backfill macro is empty so bar.close seeds it.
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
            # Range levels (None during warmup)
            "range_high": None,
            "range_low": None,
            "range_mid": None,
            "range_key_upper": None,
            "range_key_lower": None,
            "range_span_bps": None,
            "range_pct": None,
            # Volume profile (None during warmup)
            **vp_feature_values(vp),
        }
        if levels is not None:
            snap.update({
                "range_high": levels.high,  # type: ignore[union-attr]
                "range_low": levels.low,  # type: ignore[union-attr]
                "range_mid": levels.mid,  # type: ignore[union-attr]
                "range_key_upper": levels.key_upper,  # type: ignore[union-attr]
                "range_key_lower": levels.key_lower,  # type: ignore[union-attr]
                "range_span_bps": levels.span_bps,  # type: ignore[union-attr]
                "range_pct": levels.pct(bar.close),  # type: ignore[union-attr]
            })
        # Merge current micro + macro so HTF strategies see the live order-book state
        snap.update(self._micro.get(symbol, {}))
        snap.update(self._macro.get(symbol, {}))
        self._redis_ops.string_set(hl_features_interval(symbol, tf), json.dumps(snap))

    def _write_closed_candle(self, symbol: str, bar: ClosedBar) -> None:
        """Persist a bar to the per-timeframe sorted set (score = exchange_ts_ms).

        The WS feed delivers in-progress updates for the current bar, so the same
        timestamp is written repeatedly with evolving OHLCV. Each JSON payload is a
        distinct ZADD member, so we remove existing members at this score first —
        one member per bar, last write wins (the close-time write is the final bar).
        """
        candle = json.dumps({
            "time": bar.open_ts_ms,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "volume": bar.volume,
        })
        key = hl_closed_candles(symbol, bar.timeframe)
        ts = float(bar.open_ts_ms)
        self._redis_ops.sorted_set_remove_range_by_score(key, ts, ts)
        self._redis_ops.sorted_set_add(key, {candle: ts})
        self._redis_ops.sorted_set_trim(key, _CLOSED_CANDLES_MAXLEN)

    def _write_snapshot(self, symbol: str) -> None:
        """Serialise the current snapshot to Redis."""
        snapshot = self.get_snapshot(symbol)
        self._redis_ops.string_set(hl_features(symbol), json.dumps(snapshot))
