"""Single source of truth for the application's display timezone and trading day.

Internal storage and computation stay in UTC; this module is used only at the
edges (dashboard responses, log lines, the operator TUI) to render times for the
human reading them. The zone is configurable via the ``APP_TZ`` env var and
defaults to ``Europe/Amsterdam`` — the canonical PolyScalper trading-day
timezone (ADR-006).

It deliberately does NOT depend on the OS timezone, so the dev box (macOS,
Europe/Amsterdam) and the prod VPS (UTC) render times identically.

The **trading day** boundary is also managed here (Phase 2, ADR-006): all daily
caps (drawdown pause, LLM spend, Polymarket trade count) and the EOD report share
a single Amsterdam calendar day so the cap window the operator enforces matches
the window they review.  On DST switch days the window is 23h (spring-forward,
last Sun Mar) or 25h (fall-back, last Sun Oct) — both are intentional and tested.
"""

import os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

_DEFAULT_APP_TZ = "Europe/Amsterdam"


def app_tz_name() -> str:
    """Configured display timezone name (``APP_TZ`` env, default Europe/Amsterdam)."""
    return os.environ.get("APP_TZ") or _DEFAULT_APP_TZ


def display_tz() -> ZoneInfo:
    """ZoneInfo for the configured display timezone."""
    return ZoneInfo(app_tz_name())


def now_display() -> datetime:
    """Current time as an aware datetime in the display timezone."""
    return datetime.now(display_tz())


def tz_label(when: datetime | None = None) -> str:
    """DST-aware abbreviation for the display zone (e.g. 'CEST', 'CET', 'UTC')."""
    moment = when if when is not None else now_display()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=display_tz())
    return moment.strftime("%Z")


# ---------------------------------------------------------------------------
# Trading-day boundary helpers (Phase 2, D2 fix, ADR-006)
# ---------------------------------------------------------------------------


def current_trading_day() -> date:
    """Today's trading day in the configured timezone (default Amsterdam)."""
    return datetime.now(display_tz()).date()


def trading_day_bounds(day: date) -> tuple[int, int]:
    """Return ``[start_ms, end_ms)`` epoch-millisecond bounds for one trading day.

    The day boundary is computed in the configured trading timezone (``APP_TZ``,
    default ``Europe/Amsterdam``), so:

    * A normal day is exactly 24 hours wide.
    * The spring-forward transition day (last Sun Mar) is 23 hours wide.
    * The fall-back transition day (last Sun Oct) is 25 hours wide.

    The returned half-open interval ``[start_ms, end_ms)`` works naturally with
    SQL ``BETWEEN`` (``entry_ts_ms >= start_ms AND entry_ts_ms < end_ms``) and
    with the ``get_trade_logs_since`` Redis helper (pass ``start_ms / 1000``).

    This is the **single source of truth** for all daily cap / EOD report windows.
    Use it instead of UTC midnight arithmetic in the executor, TA agent, spend
    tracker, and performance service so that caps and reporting always cover the
    same trade set.
    """
    tz = display_tz()
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = start + timedelta(days=1)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)
