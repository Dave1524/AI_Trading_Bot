"""Tests for config.environment — APP_ENV resolution."""

import pytest

from config.environment import app_env, is_development, is_production


@pytest.fixture(autouse=True)
def _clear_app_env(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)


def test_defaults_to_development_when_unset():
    assert app_env() == "development"
    assert is_development() is True
    assert is_production() is False


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("production", "production"),
        ("prod", "production"),
        ("PRODUCTION", "production"),
        ("  production  ", "production"),
        ("development", "development"),
        ("dev", "development"),
        ("garbage", "development"),
        ("", "development"),
    ],
)
def test_app_env_normalization(monkeypatch, raw, expected):
    monkeypatch.setenv("APP_ENV", raw)
    assert app_env() == expected


def test_is_production_true_only_for_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    assert is_production() is True
    assert is_development() is False
