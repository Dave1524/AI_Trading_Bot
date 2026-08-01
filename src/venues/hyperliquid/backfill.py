"""CandleBackfiller — replay recent 1m history to warm 5m/15m/1h indicators on startup.

The OnlineFeatureEngine's Streaming{ATR,EMA,ADX} and RollingRangeLevels/RollingVolumeProfile
for the 5m/15m/1h timeframes warm only from live data: atr_5m needs 14 closed 5m bars
(~70 min), ema21_5m needs 21 (~105 min), ema20_15m needs 20 closed 15m bars (~5 h), and
adx_15m (StreamingADX(14) — the regime gate's HTF trend axis, HL-PR-06) needs ~30 closed
15m bars (~7.5 h) of CONTINUOUS uptime. Because the HL stack restarts every few hours,
those indicators rarely populate from live data alone — which disables the Trend/Breakout
strategies and, for adx_15m, silently stops hl:regime:current from publishing for ~1 h
after every restart.

C2 (Net-Edge Reset, story 258): the range/VP families
(RollingRangeLevels/RollingVolumeProfile, both driven by RANGE_MIN_BARS_DEFAULT=60 in
features/range_levels.py) are the ACTUAL binding warmup constraint for HTF, not ADX —
they need > min_bars (60) closed bars of that interval's OWN cadence before the first
non-None (see RollingRangeLevels.update docstring), which for 1h is 61 closed 1h bars
(~61 h), well past ADX's ~30-bar (~30 h) floor. Replaying the default lookback of 1m
candles through the feature engine before going live (the same CandleAggregator path
live 15m/1h bars use, so no train-serve skew) makes 5m/15m/1h features — atr/adx/bb/
range/vp included — available within seconds instead of dark for days.
"""

from __future__ import annotations

import logging

from domain.events import Candle
from venues.hyperliquid.info_client import HLInfoClient
from venues.hyperliquid.normalize import candle_from_snapshot_row

logger = logging.getLogger("polyscalper.venues.hl.backfill")

_INTERVAL = "1m"
_MIN_MS = 60_000
# The binding HTF warmup constraint (C2) is RollingRangeLevels/RollingVolumeProfile's
# min_bars=60: the first non-None level needs min_bars + 1 = 61 CLOSED bars of the
# TARGET interval's own cadence (features/range_levels.py — the same window/min_bars
# count is reused verbatim for every interval's TA family, so 61 closed bars means
# 61 * 60 = 3_660 closed 1m min for 1h, dwarfing StreamingADX(14)'s ~30-bar (~1_800 min)
# floor and 15m's 61 * 15 = 915 min. 4_800 min (80 h) seeds 80 closed 1h bars / 320
# closed 15m bars — ~1.3x headroom past the 1h range/vp floor — so atr/adx/bb/range/vp
# are warm within seconds of restart at 15m AND 1h instead of dark for days.
# test_default_lookback_seeds_enough_bars_for_htf_warmup (+ test_default_lookback_warms_adx_15m)
# pin this arithmetic.
_DEFAULT_LOOKBACK_MIN = 4800

# Hard row ceiling of HL's `candleSnapshot` endpoint, measured against the live API
# (2026-08-01): a 4_800-minute 1m request returns 4_801 rows (complete), a 6_000-minute
# one returns 5_197 (SILENTLY truncated — no error, no flag). `fetch` issues ONE
# un-chunked request, so a lookback past this ceiling does not fail; it quietly returns
# a short series and the HTF features stay dark, which is precisely the failure C2's
# lookback raise exists to remove. The mocked warmup test cannot catch that (its fake
# client always returns everything asked for), so the ceiling is pinned as a constant
# here and asserted by test_hl_backfill.py instead.
_MAX_SNAPSHOT_ROWS = 5_000

# Milliseconds per HTF interval — used to translate a bar `depth` into a REST lookback
# window. Mirrors CandleAggregator's bucket sizes (single source of truth there).
_INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}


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
        self._warn_if_short(symbol, len(rows))
        candles = [
            candle_from_snapshot_row(row) for row in rows if self._is_closed(row, now_ms)
        ]
        candles.sort(key=lambda candle: candle.exchange_ts)
        return candles

    def _warn_if_short(self, symbol: str, row_count: int) -> None:
        """Make a truncated snapshot LOUD — the venue returns short series silently.

        A short read is not an error to the caller: the engine warms on whatever it
        gets, so the only symptom is HTF features staying None for hours (the 06-30
        dark-window class). Warn rather than raise — a partial backfill is still
        better than none, and startup must not hard-fail on a venue hiccup.
        """
        if row_count >= self._lookback_min:
            return
        ceiling_hint = (
            f" The request exceeds the endpoint's ~{_MAX_SNAPSHOT_ROWS}-row ceiling, so"
            " this is truncation, not missing history — lower lookback_min or page the"
            " request."
            if self._lookback_min > _MAX_SNAPSHOT_ROWS
            else ""
        )
        logger.warning(
            "[hl_backfill] %s: candleSnapshot returned %d rows for a %d-minute 1m "
            "lookback — HTF warmup may be short and 15m/1h features may stay dark.%s",
            symbol,
            row_count,
            self._lookback_min,
            ceiling_hint,
        )

    def fetch_interval(
        self, symbol: str, interval: str, *, depth: int, now_ms: int
    ) -> list[Candle]:
        """Return up to ``depth`` closed HTF candles for ``symbol`` at ``interval``.

        HTF (re-basing epic) startup warmup: the 1d strategies (hl_ewmac 64/256,
        hl_v_reversal, hl_range_reversion) accrue only one daily bar/day from the
        live stream, so a cold start would take months to warm. Seeding ``depth``
        bars of HTF history from the same ``candleSnapshot`` REST path the 1m
        backfill uses warms them in seconds.

        Oldest-first, with the still-forming bar dropped (``_is_closed``) so the
        live WS feed owns the current period — no duplicate/partial HTF bar.
        Unknown intervals fall back to 1m granularity for the lookback window.
        """
        interval_ms = _INTERVAL_MS.get(interval, _MIN_MS)
        start_ms = now_ms - depth * interval_ms
        rows = self._info_client.get_candle_snapshot(
            symbol, interval, start_ms, now_ms
        )
        candles = [
            candle_from_snapshot_row(row)
            for row in rows
            if self._is_closed(row, now_ms)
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
