"""Single source of truth for the application's display timezone.

Internal storage and computation stay in UTC; this module is used only at the
edges (dashboard responses, log lines, the operator TUI) to render times for the
human reading them. The zone is configurable via the ``APP_TZ`` env var and
defaults to ``Europe/Amsterdam`` — the canonical PolyScalper trading-day
timezone (ADR-006).

It deliberately does NOT depend on the OS timezone, so the dev box (macOS,
Europe/Amsterdam) and the prod VPS (UTC) render times identically.
"""

import os
from datetime import datetime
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
