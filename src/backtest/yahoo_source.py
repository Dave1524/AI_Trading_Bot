"""YahooDataSource — yfinance OHLC rows mapped to domain ``Candle`` events.

Every Yahoo bar is fed to the engine as the BASE timeframe unit (``Timeframe.M1``)
with **synthetic uniform timestamps** (``exchange_ts = base + i * 60_000``). The
``CandleAggregator`` then derives the "5m" / "15m" features as 5-bar / 15-bar
aggregates of the base bar — on daily data that is 5-day / 15-day structure.
*Naming caveat:* the ``_5m`` / ``_15m`` snapshot keys therefore mean "5-bar" /
"15-bar" here; this cosmetic debt is accepted for Phase 1 (see brief).

yfinance is an optional dependency: the import is lazy so the module loads (and
the pure ``candles_from_frame`` mapper is testable) without it installed.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from domain.events import Candle
from domain.types import Timeframe

_M1_MS = 60_000
_OHLCV_COLUMNS = ("Open", "High", "Low", "Close", "Volume")
# Non-zero base epoch (2020-01-01 UTC). Strategies that bucket on updated_ts_ms
# (e.g. v_reversal's `if not ts` guard) treat ts==0 as "no timestamp" and drop
# that bar's close, so the first synthetic bar must carry a truthy timestamp.
_DEFAULT_BASE_TS_MS = 1_577_836_800_000


class YahooDataSource:
    """Replay a symbol's yfinance OHLC history as domain ``Candle`` events.

    Args:
        symbol: yfinance ticker, e.g. ``"BTC-USD"`` / ``"ETH-USD"`` / ``"SPY"``.
        start, end: ISO date strings (``"2015-01-01"``), passed to ``yfinance``.
        interval: yfinance interval (``"1d"`` / ``"1h"`` / ``"5m"`` …). Cosmetic
            only — every bar becomes one base ``Timeframe.M1`` candle regardless.
        base_ts_ms: epoch ms assigned to the first bar; each subsequent bar is
            one minute later (synthetic uniform spacing).
    """

    def __init__(
        self,
        symbol: str,
        start: str,
        end: str,
        interval: str = "1d",
        *,
        base_ts_ms: int = _DEFAULT_BASE_TS_MS,
    ) -> None:
        self._symbol = symbol
        self._start = start
        self._end = end
        self._interval = interval
        self._base_ts_ms = base_ts_ms

    def events(self) -> Iterator[Candle]:
        """Yield one ``Candle`` per yfinance bar, oldest-first."""
        yield from candles_from_frame(
            self._fetch_frame(), self._symbol, base_ts_ms=self._base_ts_ms
        )

    def _fetch_frame(self) -> Any:
        """Download the OHLC frame via yfinance (lazy import; clear error if absent)."""
        try:
            import yfinance as yf
        except ImportError as exc:  # pragma: no cover - environment-dependent
            raise RuntimeError(
                "YahooDataSource requires yfinance — install it with "
                "`pip install yfinance` (it is an optional backtest dependency)."
            ) from exc
        return yf.download(
            self._symbol,
            start=self._start,
            end=self._end,
            interval=self._interval,
            auto_adjust=False,
            progress=False,
        )


def candles_from_frame(
    frame: Any, symbol: str, *, base_ts_ms: int = 0
) -> list[Candle]:
    """Map a yfinance-shaped OHLCV DataFrame to ordered ``Candle`` events.

    Pure (no network): tests feed a fabricated frame. Columns may be a flat
    ``Open/High/Low/Close/Volume`` index or a yfinance MultiIndex
    ``(field, ticker)`` — both are normalised. Rows with a NaN OHLC value are
    skipped (yfinance gaps); the synthetic ``exchange_ts`` still advances one
    minute per *retained* bar so timestamps stay strictly monotonic.
    """
    candles: list[Candle] = []
    for row in _normalised_rows(frame):
        ts = base_ts_ms + len(candles) * _M1_MS
        candle = _candle_from_row(row, symbol, ts)
        if candle is not None:
            candles.append(candle)
    return candles


def _candle_from_row(row: dict, symbol: str, ts_ms: int) -> Candle | None:
    """Build one ``Candle`` from a normalised OHLCV row, or None when incomplete."""
    try:
        open_, high, low, close = (
            float(row["Open"]),
            float(row["High"]),
            float(row["Low"]),
            float(row["Close"]),
        )
        volume = float(row.get("Volume", 0.0) or 0.0)
    except (TypeError, ValueError):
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
        trades=0,
    )


def _normalised_rows(frame: Any) -> list[dict]:
    """Return OHLCV rows as plain dicts, in frame order, MultiIndex-flattened."""
    flat = _flatten_columns(frame)
    columns = list(flat.columns)
    records: list[dict] = []
    for values in flat.itertuples(index=False):
        record = dict(zip(columns, values))
        records.append({col: record.get(col) for col in _OHLCV_COLUMNS})
    return records


def _flatten_columns(frame: Any) -> Any:
    """Collapse a yfinance MultiIndex column frame to a single field level."""
    columns = frame.columns
    if getattr(columns, "nlevels", 1) > 1:
        frame = frame.copy()
        frame.columns = columns.get_level_values(0)
    return frame


def _is_nan(value: float) -> bool:
    return value != value
