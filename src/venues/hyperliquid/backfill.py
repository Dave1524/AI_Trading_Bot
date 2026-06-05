"""CandleBackfiller — replay recent 1m history to warm 5m/15m indicators on startup.

The OnlineFeatureEngine's StreamingATR/EMA for the 5m and 15m timeframes warm only
from live data: atr_5m needs 14 closed 5m bars (~70 min), ema21_5m needs 21 (~105
min), and ema20_15m needs 20 closed 15m bars (~5 h) of CONTINUOUS uptime. Because the
HL stack restarts every few hours, those indicators rarely populate, which disables
the Trend and Breakout strategies. Replaying ~6 h of historical 1m candles through the
feature engine before going live makes 5m/15m features available within seconds.
"""

from __future__ import annotations

from domain.events import Candle
from venues.hyperliquid.info_client import HLInfoClient
from venues.hyperliquid.normalize import candle_from_snapshot_row

_INTERVAL = "1m"
_MIN_MS = 60_000
# 6 h of 1m bars → >20 closed 15m bars, enough to warm the slowest indicator (ema20_15m).
_DEFAULT_LOOKBACK_MIN = 360


class CandleBackfiller:
    """Fetches recent closed 1m candles for a symbol, oldest-first.

    The still-forming bar (close time in the future) is dropped so the live WS feed
    owns the current minute — avoiding a duplicate 1m bar in the current 5m/15m bucket.
    """

    def __init__(
        self, info_client: HLInfoClient, lookback_min: int = _DEFAULT_LOOKBACK_MIN
    ) -> None:
        self._info_client = info_client
        self._lookback_min = lookback_min

    def fetch(self, symbol: str, now_ms: int) -> list[Candle]:
        """Return closed 1m Candles in ``[now_ms - lookback, now_ms]``, oldest-first."""
        start_ms = now_ms - self._lookback_min * _MIN_MS
        rows = self._info_client.get_candle_snapshot(symbol, _INTERVAL, start_ms, now_ms)
        candles = [
            candle_from_snapshot_row(row) for row in rows if self._is_closed(row, now_ms)
        ]
        candles.sort(key=lambda candle: candle.exchange_ts)
        return candles

    @staticmethod
    def _is_closed(row: dict, now_ms: int) -> bool:
        """True when the row's close time ``T`` is at or before ``now_ms``."""
        close_ms = row.get("T")
        if close_ms is None:
            return True
        return int(close_ms) <= now_ms
