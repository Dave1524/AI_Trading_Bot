"""HLCandleSource — HL ``candleSnapshot`` OHLC rows as domain ``Candle`` events (Track-A A1).

Mirrors ``YahooDataSource``: every fetched HL bar (default ``1d``) is fed to the engine
as one base ``Timeframe.M1`` candle with **synthetic uniform timestamps**
(``exchange_ts = base + i * 60_000``, same non-zero base epoch), so the
``CandleAggregator`` derives the identical "5-bar / 15-bar" HTF structure the yahoo GO
verdicts were earned on — an apples-to-apples spot-vs-perp comparison.

Fetch goes through the **venue seam only** (``HLInfoClient.get_candle_snapshot``,
constructor-injectable so tests run offline; precedent: ``archive_sync`` imports
``venues.hyperliquid``). The research-side ``hl_candle_provider``/``ohlc_source``
duplicate this fetch shape, but ``src/backtest/`` may NOT import ``src/research/``
(isolation wall — ``test_hl_research_isolation.py``); that duplication is known debt
owned by the boundary. Do not "fix" it here by importing across the wall.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

from domain.events import Candle
from domain.types import Timeframe
from venues.hyperliquid.config import load_hl_config
from venues.hyperliquid.info_client import HLInfoClient

MAX_BARS = 4500  # HL caps ~5000 bars/call; stay under it with margin
_M1_MS = 60_000
# Non-zero base epoch (2020-01-01 UTC) — yahoo_source's spacing convention. Strategies
# that bucket on updated_ts_ms (v_reversal's `if not ts` guard) treat ts==0 as "no
# timestamp", so the first synthetic bar must carry a truthy timestamp.
_DEFAULT_BASE_TS_MS = 1_577_836_800_000
_DEFAULT_HL_CONFIG = "config/hyperliquid.yaml"

_INTERVAL_MS: dict[str, int] = {
    "1m": 60_000, "5m": 300_000, "15m": 900_000,
    "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000,
}


class HLCandleSource:
    """Replay a coin's HL perp OHLC history as domain ``Candle`` events.

    Args:
        symbol: HL coin, plain upper-cased (``"BTC"`` / ``"ETH"`` — not ``BTC-USD``).
        start, end: ISO date strings; the window is ``[start 00:00 UTC, end 00:00 UTC)``
            (end-exclusive, mirroring yfinance).
        interval: HL candle interval (``"1d"`` default). Cosmetic downstream — every
            bar becomes one base ``Timeframe.M1`` candle regardless.
        info_client: injectable venue seam (anything with ``get_candle_snapshot``);
            defaults to an ``HLInfoClient`` over ``config/hyperliquid.yaml``.
        base_ts_ms: epoch ms of the first synthetic bar (one minute per retained bar).
    """

    def __init__(
        self,
        symbol: str,
        start: str,
        end: str,
        interval: str = "1d",
        *,
        info_client: HLInfoClient | None = None,
        base_ts_ms: int = _DEFAULT_BASE_TS_MS,
    ) -> None:
        self._symbol = symbol.upper().strip()
        self._start_ms = _date_ms(start)
        self._end_ms = _date_ms(end)
        self._interval = interval
        self._interval_ms = _interval_ms(interval)
        self._base_ts_ms = base_ts_ms
        self._info_client = info_client if info_client is not None else _default_info_client()

    def events(self) -> Iterator[Candle]:
        """Yield one ``Candle`` per fetched HL bar, oldest-first."""
        yield from candles_from_hl_rows(
            self._fetch_rows(), self._symbol, base_ts_ms=self._base_ts_ms
        )

    def _fetch_rows(self) -> list[dict]:
        """Paginate the window in ≤MAX_BARS chunks; de-dup boundaries; ascend by ``t``."""
        step_ms = MAX_BARS * self._interval_ms
        merged: dict[int, dict] = {}
        cursor = self._start_ms
        while cursor < self._end_ms:
            page_end = min(cursor + step_ms, self._end_ms)
            page = self._info_client.get_candle_snapshot(
                self._symbol, self._interval, cursor, page_end
            )
            for t, row in _rows_in_window(page, self._start_ms, self._end_ms):
                merged.setdefault(t, row)
            cursor = page_end
        return [merged[t] for t in sorted(merged)]


def candles_from_hl_rows(
    rows: list, symbol: str, *, base_ts_ms: int = _DEFAULT_BASE_TS_MS
) -> list[Candle]:
    """Map HL ``candleSnapshot`` rows to ordered ``Candle`` events (pure, no network).

    Mirrors ``yahoo_source.candles_from_frame``: malformed/NaN rows are skipped, and the
    synthetic ``exchange_ts`` advances one minute per *retained* bar so timestamps stay
    strictly monotonic. ``trades`` = ``int(row["n"])``, ``volume`` = ``float(row["v"])``.
    """
    candles: list[Candle] = []
    for row in rows:
        ts = base_ts_ms + len(candles) * _M1_MS
        candle = _candle_from_row(row, symbol, ts)
        if candle is not None:
            candles.append(candle)
    return candles


def _candle_from_row(row: dict, symbol: str, ts_ms: int) -> Candle | None:
    """Build one ``Candle`` from a raw HL row, or None when incomplete/malformed."""
    try:
        open_, high, low, close = (
            float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"])
        )
        volume = float(row.get("v", 0.0) or 0.0)
        trades = int(row.get("n", 0) or 0)
    except (KeyError, TypeError, ValueError):
        return None
    if any(_is_nan(v) for v in (open_, high, low, close)):
        return None
    return Candle(
        exchange_ts=ts_ms,
        market=symbol,
        timeframe=Timeframe.M1,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=0.0 if _is_nan(volume) else volume,
        trades=trades,
    )


def _rows_in_window(page: object, start_ms: int, end_ms: int) -> Iterator[tuple[int, dict]]:
    """Yield ``(t, row)`` for well-formed rows inside ``[start_ms, end_ms)``."""
    if not isinstance(page, list):
        return
    for row in page:
        try:
            t = int(row["t"])
        except (KeyError, TypeError, ValueError):
            continue
        if start_ms <= t < end_ms:
            yield t, row


def _interval_ms(interval: str) -> int:
    try:
        return _INTERVAL_MS[interval]
    except KeyError as exc:
        raise ValueError(f"Unsupported HL interval: {interval!r}") from exc


def _date_ms(iso_date: str) -> int:
    moment = datetime.fromisoformat(iso_date)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp() * 1000)


def _default_info_client() -> HLInfoClient:
    if not Path(_DEFAULT_HL_CONFIG).exists():
        raise RuntimeError(
            f"HLCandleSource needs {_DEFAULT_HL_CONFIG} (venue endpoints) "
            "or an injected info_client."
        )
    return HLInfoClient(load_hl_config(_DEFAULT_HL_CONFIG))


def _is_nan(value: float) -> bool:
    return value != value
