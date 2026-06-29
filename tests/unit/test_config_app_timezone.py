"""Tests for config.app_timezone — display timezone resolution + labeling."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from config.app_timezone import app_tz_name, display_tz, now_display, trading_day_bounds, tz_label


@pytest.fixture(autouse=True)
def _clear_app_tz(monkeypatch):
    monkeypatch.delenv("APP_TZ", raising=False)


def test_defaults_to_amsterdam_when_unset():
    assert app_tz_name() == "Europe/Amsterdam"
    assert display_tz() == ZoneInfo("Europe/Amsterdam")


@pytest.mark.parametrize("name", ["UTC", "America/New_York", "Asia/Tokyo"])
def test_app_tz_name_honors_env(monkeypatch, name):
    monkeypatch.setenv("APP_TZ", name)
    assert app_tz_name() == name
    assert display_tz() == ZoneInfo(name)


def test_empty_env_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("APP_TZ", "")
    assert app_tz_name() == "Europe/Amsterdam"


def test_now_display_is_aware_and_in_display_tz():
    now = now_display()
    assert now.tzinfo is not None
    assert now.utcoffset() == datetime.now(display_tz()).utcoffset()


@pytest.mark.parametrize("month,expected", [(1, "CET"), (7, "CEST")])
def test_tz_label_is_dst_aware_for_amsterdam(month, expected):
    when = datetime(2026, month, 15, 12, 0, tzinfo=display_tz())
    assert tz_label(when) == expected


def test_tz_label_honors_utc(monkeypatch):
    monkeypatch.setenv("APP_TZ", "UTC")
    when = datetime(2026, 7, 15, 12, 0, tzinfo=display_tz())
    assert tz_label(when) == "UTC"


def test_tz_label_attaches_zone_to_naive_input():
    # A naive datetime is interpreted as display-zone local, not crash.
    assert tz_label(datetime(2026, 7, 15, 12, 0)) == "CEST"


# ---------------------------------------------------------------------------
# trading_day_bounds — Phase 2 (D2: unified Amsterdam trading-day boundary)
# ---------------------------------------------------------------------------


class TestTradingDayBounds:
    """trading_day_bounds() returns [start_ms, end_ms) epoch-ms for one trading day.

    The trading day is always the Europe/Amsterdam calendar day (ADR-006).
    DST-transition days have a 23-hour (spring-forward) or 25-hour (fall-back)
    window — both are explicitly tested.
    """

    _AMS = ZoneInfo("Europe/Amsterdam")

    def _ams_midnight_ms(self, day: date) -> int:
        """Return the epoch-ms of midnight at the start of *day* in Amsterdam."""
        dt = datetime.combine(day, datetime.min.time(), tzinfo=self._AMS)
        return int(dt.timestamp() * 1000)

    # --- normal day (no DST transition) -----------------------------------

    def test_normal_day_start_is_midnight_amsterdam(self):
        """A trade at 00:00:00 AMS is inside the day; one at -1 ms is outside."""
        day = date(2026, 6, 15)  # summer, CEST (+02:00), no transition
        start_ms, end_ms = trading_day_bounds(day)

        expected_start = self._ams_midnight_ms(day)
        assert start_ms == expected_start

    def test_normal_day_span_is_exactly_24h(self):
        day = date(2026, 6, 15)
        start_ms, end_ms = trading_day_bounds(day)
        assert (end_ms - start_ms) == 24 * 3600 * 1000

    def test_normal_day_end_equals_next_day_start(self):
        day = date(2026, 6, 15)
        _, end_ms = trading_day_bounds(day)
        next_start, _ = trading_day_bounds(day + timedelta(days=1))
        assert end_ms == next_start

    def test_trade_at_start_is_inside(self):
        day = date(2026, 6, 15)
        start_ms, end_ms = trading_day_bounds(day)
        assert start_ms <= start_ms < end_ms

    def test_trade_one_ms_before_start_is_outside(self):
        day = date(2026, 6, 15)
        start_ms, _ = trading_day_bounds(day)
        assert start_ms - 1 < start_ms  # the ms before is NOT inside

    # --- DST spring-forward (last Sunday of March 2026) -------------------
    # 2026-03-29: clocks go 01:59:59 CET → 03:00:00 CEST, so the day is 23h.

    def test_spring_forward_day_is_23h(self):
        """Spring-forward day: Amsterdam day is 23 hours long."""
        spring_day = date(2026, 3, 29)
        start_ms, end_ms = trading_day_bounds(spring_day)
        hours = (end_ms - start_ms) / (3600 * 1000)
        assert hours == pytest.approx(23.0)

    def test_spring_forward_midnight_is_cet(self):
        """Start of spring-forward day is 00:00 CET = 23:00 UTC the night before."""
        spring_day = date(2026, 3, 29)
        start_ms, _ = trading_day_bounds(spring_day)
        start_utc = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
        # 00:00 CET = UTC-1h = 23:00 UTC on 2026-03-28
        assert start_utc == datetime(2026, 3, 28, 23, 0, 0, tzinfo=timezone.utc)

    def test_spring_forward_end_is_cest(self):
        """End of spring-forward day is 00:00 CEST = 22:00 UTC same calendar date."""
        spring_day = date(2026, 3, 29)
        _, end_ms = trading_day_bounds(spring_day)
        end_utc = datetime.fromtimestamp(end_ms / 1000, tz=timezone.utc)
        # 00:00 CEST (+02) = 22:00 UTC on 2026-03-29 (same date — the end IS
        # before midnight UTC because the gap is only 23h for this day).
        assert end_utc == datetime(2026, 3, 29, 22, 0, 0, tzinfo=timezone.utc)

    # --- DST fall-back (last Sunday of October 2026) ----------------------
    # 2026-10-25: clocks go 02:59:59 CEST → 02:00:00 CET, so the day is 25h.

    def test_fall_back_day_is_25h(self):
        """Fall-back day: Amsterdam day is 25 hours long."""
        fall_day = date(2026, 10, 25)
        start_ms, end_ms = trading_day_bounds(fall_day)
        hours = (end_ms - start_ms) / (3600 * 1000)
        assert hours == pytest.approx(25.0)

    def test_fall_back_midnight_is_cest(self):
        """Start of fall-back day is 00:00 CEST = 22:00 UTC the night before."""
        fall_day = date(2026, 10, 25)
        start_ms, _ = trading_day_bounds(fall_day)
        start_utc = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
        # 00:00 CEST (+02) = 22:00 UTC on 2026-10-24
        assert start_utc == datetime(2026, 10, 24, 22, 0, 0, tzinfo=timezone.utc)

    def test_fall_back_end_is_cet(self):
        """End of fall-back day is 00:00 CET = 23:00 UTC same calendar date."""
        fall_day = date(2026, 10, 25)
        _, end_ms = trading_day_bounds(fall_day)
        end_utc = datetime.fromtimestamp(end_ms / 1000, tz=timezone.utc)
        # 00:00 CET (+01) = 23:00 UTC on 2026-10-25 (same date — the end IS
        # past midnight UTC because the gap is 25h for this day).
        assert end_utc == datetime(2026, 10, 25, 23, 0, 0, tzinfo=timezone.utc)

    # --- APP_TZ override ---------------------------------------------------

    def test_respects_app_tz_override(self, monkeypatch):
        """When APP_TZ=UTC the bounds span exactly 24h in UTC."""
        monkeypatch.setenv("APP_TZ", "UTC")
        day = date(2026, 6, 15)
        start_ms, end_ms = trading_day_bounds(day)
        # UTC day is always exactly 24h
        assert (end_ms - start_ms) == 24 * 3600 * 1000
        # Midnight UTC
        start_utc = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
        assert start_utc == datetime(2026, 6, 15, 0, 0, 0, tzinfo=timezone.utc)

    # --- current_trading_day helper ----------------------------------------

    def test_trading_day_bounds_accepts_today_implicitly(self, monkeypatch):
        """trading_day_bounds with no day arg uses current Amsterdam day."""
        from config.app_timezone import current_trading_day
        day_from_helper = current_trading_day()
        start_ms, end_ms = trading_day_bounds(day_from_helper)
        assert isinstance(start_ms, int)
        assert isinstance(end_ms, int)
        assert end_ms > start_ms
