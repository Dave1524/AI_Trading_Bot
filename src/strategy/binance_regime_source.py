"""Live regime ADX sourced from Binance USD-M perp klines (WI-4).

WHY. The HL-derived ``adx_15m`` (1m WS flood aggregated to 15m) is noisy and, worse,
``None`` for ~28 15m bars after every restart — during that window the classifier
publishes nothing, the allocator falls to "unknown", and ALL setups go active (no gating).
Binance USD-M perp klines are deep + clean + native 15m OHLC and a tight perp-vs-perp proxy
for the HL BTC/ETH perp. Polling them and computing ADX off the SHARED
``features.ta.StreamingADX(14)`` gives a stable, immediately-warm regime LABEL.

BOUNDARY — regime only. This feeds the slow, direction-agnostic regime LABEL. Trading
signals + execution stay on HL data; the VOLATILE axis (``atr_1m``) stays on HL.

PARITY. ADX is the single ``features.ta.StreamingADX`` shared across live regime, research
screen, and backtest — never forked. BOOT BACKFILL: each ``adx_15m`` call refetches the
trailing window and recomputes from scratch, so the indicator is warm on the FIRST cycle
(the warm-up gap is closed). The network seam is the ``fetch`` callable — the agent injects
the real ``market_data.binance_klines.fetch_recent`` in prod and a fake in tests.

FAILURE-SAFE. Any error inside this module surfaces as ``adx_15m`` returning ``None``; the
CALLER (RegimeClassifierAgent) then falls back to the HL-derived ``adx_1m`` already in
``hl:features`` so regime never goes dark — it only degrades.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from features.ta import StreamingADX
from market_data.binance_klines import fetch_recent, symbol_for

logger = logging.getLogger("polyscalper.strategy.binance_regime")

# Fetch this many trailing bars per cycle. StreamingADX(14) needs ~2*period bars to emit;
# a generous window keeps the value stable and warm immediately after boot.
_BACKFILL_BARS = 200

# url->bytes default network getter lives in market_data; the source-level seam is a
# (symbol, interval, limit) -> rows callable so tests can inject fixed kline arrays.
FetchKlines = Callable[[str, str, int], list]


class BinanceRegimeSource:
    """Compute ``adx_15m`` per symbol from Binance perp klines via the shared StreamingADX.

    Stateless across calls by design: each ``adx_15m`` recomputes from a freshly-fetched
    trailing window, so a restart is instantly warm and there is no drift between cycles.
    """

    def __init__(
        self,
        symbols: list[str],
        *,
        interval: str = "15m",
        period: int = 14,
        backfill_bars: int = _BACKFILL_BARS,
        fetch: FetchKlines | None = None,
    ) -> None:
        self._symbols = list(symbols)
        self._interval = interval
        self._period = period
        self._backfill_bars = max(backfill_bars, 2 * period + 1)
        self._fetch: FetchKlines = fetch or self._default_fetch

    def _default_fetch(self, symbol: str, interval: str, limit: int) -> list:
        """Prod seam: trailing-window fetch off the shared stdlib urllib getter."""
        return fetch_recent(symbol_for(symbol), interval, limit)

    def adx_15m(self, symbol: str) -> float | None:
        """Latest Binance-derived 15m ADX for ``symbol``; ``None`` on any failure/warmup.

        Returning ``None`` is the fail-safe contract — the caller falls back to the
        HL-derived ``adx_1m`` so regime degrades rather than goes dark.
        """
        try:
            rows = self._fetch(symbol, self._interval, self._backfill_bars)
        except Exception as exc:  # noqa: BLE001 — any network/parse error must fail-safe
            logger.warning("[binance_regime] fetch failed for %s: %s", symbol, exc)
            return None
        if not rows:
            return None

        adx = StreamingADX(self._period)
        prev_close: float | None = None
        latest: float | None = None
        for row in rows:
            try:
                high, low, close = float(row[2]), float(row[3]), float(row[4])
            except (IndexError, TypeError, ValueError) as exc:
                logger.warning("[binance_regime] malformed kline for %s: %s", symbol, exc)
                return None
            out = adx.update(high, low, prev_close)
            if out is not None:
                latest = out
            prev_close = close
        return latest
