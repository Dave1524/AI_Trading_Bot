"""Tests for config.app_timezone — display timezone resolution + labeling."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from config.app_timezone import app_tz_name, display_tz, now_display, tz_label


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
