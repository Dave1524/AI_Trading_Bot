"""CandleAggregator: derive 5m, 15m, 1h, 4h and 1d bars from a stream of 1m candles.

Wall-clock boundary logic:
  5m  bucket = exchange_ts_ms // 300_000 * 300_000
  15m bucket = exchange_ts_ms // 900_000 * 900_000
  1h  bucket = exchange_ts_ms // 3_600_000 * 3_600_000
  4h  bucket = exchange_ts_ms // 14_400_000 * 14_400_000
  1d  bucket = exchange_ts_ms // 86_400_000 * 86_400_000

A bucket change on the incoming bar means the previous bucket is now closed.
"""

from __future__ import annotations

from dataclasses import dataclass

from domain.events import Candle

_5M_MS = 300_000
_15M_MS = 900_000
_1H_MS = 3_600_000
_4H_MS = 14_400_000
_1D_MS = 86_400_000

# All bar intervals known to the aggregator.  StrategyMeta.bar_interval is validated
# against this set so there is a single source of truth for valid intervals.
KNOWN_BAR_INTERVALS: frozenset[str] = frozenset({"1m", "5m", "15m", "1h", "4h", "1d"})

# Single source of truth for interval -> wall-clock duration. Derived from the
# millisecond boundary constants above so the seconds and bucketing never drift.
_BAR_INTERVAL_SECONDS: dict[str, float] = {
    "1m": 60.0,
    "5m": _5M_MS / 1000.0,
    "15m": _15M_MS / 1000.0,
    "1h": _1H_MS / 1000.0,
    "4h": _4H_MS / 1000.0,
    "1d": _1D_MS / 1000.0,
}


def bar_interval_seconds(bar_interval: str, default: float | None = None) -> float:
    """Wall-clock seconds in one bar of ``bar_interval`` (e.g. ``"1d"`` -> 86400.0).

    The one owner of the interval->duration mapping, shared by the risk agent's
    staleness gate, the funding pro-rater, and the research label generator. An
    unknown interval returns ``default`` when one is given, else raises
    ``ValueError`` — callers that already validated against ``KNOWN_BAR_INTERVALS``
    never reach the fallback.
    """
    seconds = _BAR_INTERVAL_SECONDS.get(str(bar_interval))
    if seconds is not None:
        return seconds
    if default is not None:
        return default
    raise ValueError(
        f"bar_interval {bar_interval!r} not in {sorted(_BAR_INTERVAL_SECONDS)}"
    )


@dataclass
class ClosedBar:
    """Aggregated OHLCV bar emitted by CandleAggregator."""

    symbol: str
    timeframe: str      # "1m", "5m", "15m", "1h", or "4h"
    open_ts_ms: int     # bucket start timestamp (ms epoch)
    open: float
    high: float
    low: float
    close: float
    volume: float
    trades: int
    bar_count: int      # number of 1m bars aggregated (always 1 for 1m bars)


def _append_or_replace(bars: list[Candle], bar: Candle) -> None:
    """Accumulate a 1m bar; in-progress WS re-deliveries of the same bar replace it.

    The feed sends multiple snapshots per minute for the open bar (same exchange_ts,
    evolving OHLCV). Appending each would double-count volume/trades in the
    aggregated 5m/15m bars.
    """
    if bars and bars[-1].exchange_ts == bar.exchange_ts:
        bars[-1] = bar
    else:
        bars.append(bar)


def _aggregate_bars(bars: list[Candle], timeframe: str) -> ClosedBar:
    """Aggregate a list of 1m Candle objects into a single ClosedBar."""
    first = bars[0]
    return ClosedBar(
        symbol=first.market,
        timeframe=timeframe,
        open_ts_ms=first.exchange_ts,
        open=first.open,
        high=max(b.high for b in bars),
        low=min(b.low for b in bars),
        close=bars[-1].close,
        volume=sum(b.volume for b in bars),
        trades=sum(b.trades for b in bars),
        bar_count=len(bars),
    )


class CandleAggregator:
    """Accumulates 1m Candle events and emits higher-timeframe ClosedBars.

    One instance per symbol.
    """

    def __init__(self) -> None:
        # 5m state
        self._5m_bucket: int | None = None
        self._5m_bars: list[Candle] = []
        # 15m state
        self._15m_bucket: int | None = None
        self._15m_bars: list[Candle] = []
        # 1h state
        self._1h_bucket: int | None = None
        self._1h_bars: list[Candle] = []
        # 4h state
        self._4h_bucket: int | None = None
        self._4h_bars: list[Candle] = []
        # 1d state (A3: daily bar for GO strategies hl_range_reversion + hl_v_reversal)
        self._1d_bucket: int | None = None
        self._1d_bars: list[Candle] = []

    def on_1m_close(self, bar: Candle) -> list[ClosedBar]:
        """Process a closed 1m bar; return all ClosedBars produced.

        Always includes the 1m ClosedBar; may also include 5m and/or 15m bars
        when their wall-clock boundaries are crossed.
        """
        result: list[ClosedBar] = []

        # Emit the 1m bar
        result.append(
            ClosedBar(
                symbol=bar.market,
                timeframe="1m",
                open_ts_ms=bar.exchange_ts,
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                volume=bar.volume,
                trades=bar.trades,
                bar_count=1,
            )
        )

        ts = bar.exchange_ts
        bucket_5m = ts // _5M_MS * _5M_MS
        bucket_15m = ts // _15M_MS * _15M_MS
        bucket_1h = ts // _1H_MS * _1H_MS
        bucket_4h = ts // _4H_MS * _4H_MS
        bucket_1d = ts // _1D_MS * _1D_MS

        # --- 5m aggregation ---
        if self._5m_bucket is None:
            # First bar ever
            self._5m_bucket = bucket_5m
        elif bucket_5m > self._5m_bucket:
            # Bucket boundary crossed → emit accumulated bars for the old bucket
            if self._5m_bars:
                result.append(_aggregate_bars(self._5m_bars, "5m"))
            self._5m_bars = []
            self._5m_bucket = bucket_5m

        _append_or_replace(self._5m_bars, bar)

        # --- 15m aggregation ---
        if self._15m_bucket is None:
            self._15m_bucket = bucket_15m
        elif bucket_15m > self._15m_bucket:
            if self._15m_bars:
                result.append(_aggregate_bars(self._15m_bars, "15m"))
            self._15m_bars = []
            self._15m_bucket = bucket_15m

        _append_or_replace(self._15m_bars, bar)

        # --- 1h aggregation ---
        if self._1h_bucket is None:
            self._1h_bucket = bucket_1h
        elif bucket_1h > self._1h_bucket:
            if self._1h_bars:
                result.append(_aggregate_bars(self._1h_bars, "1h"))
            self._1h_bars = []
            self._1h_bucket = bucket_1h

        _append_or_replace(self._1h_bars, bar)

        # --- 4h aggregation ---
        if self._4h_bucket is None:
            self._4h_bucket = bucket_4h
        elif bucket_4h > self._4h_bucket:
            if self._4h_bars:
                result.append(_aggregate_bars(self._4h_bars, "4h"))
            self._4h_bars = []
            self._4h_bucket = bucket_4h

        _append_or_replace(self._4h_bars, bar)

        # --- 1d aggregation (A3: daily bar for GO strategies) ---
        if self._1d_bucket is None:
            self._1d_bucket = bucket_1d
        elif bucket_1d > self._1d_bucket:
            if self._1d_bars:
                result.append(_aggregate_bars(self._1d_bars, "1d"))
            self._1d_bars = []
            self._1d_bucket = bucket_1d

        _append_or_replace(self._1d_bars, bar)

        return result

    def current_partial_bars(self) -> list[ClosedBar]:
        """The forming (not-yet-closed) higher-timeframe bars for the open buckets.

        Returned WITHOUT mutating bucket state so a caller can persist the live
        bar on every 1m update — otherwise the in-progress 5m/15m/1h bar is
        invisible until its bucket closes (the chart then lags the live mark by
        up to one bar interval). 1m has no partial: on_1m_close already emits it
        on every tick.
        """
        partials: list[ClosedBar] = []
        if self._5m_bars:
            partials.append(_aggregate_bars(self._5m_bars, "5m"))
        if self._15m_bars:
            partials.append(_aggregate_bars(self._15m_bars, "15m"))
        if self._1h_bars:
            partials.append(_aggregate_bars(self._1h_bars, "1h"))
        if self._4h_bars:
            partials.append(_aggregate_bars(self._4h_bars, "4h"))
        if self._1d_bars:
            partials.append(_aggregate_bars(self._1d_bars, "1d"))
        return partials
