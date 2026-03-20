"""Unified agents Phase 1: trading.venues config and validation."""

import textwrap
from pathlib import Path

import pytest

from config import TradingConfig, load_config


def test_defaults_trading_venues_polymarket():
    cfg = load_config()
    assert cfg.trading.venues == ["polymarket"]


def test_globalconfig_has_trading_tradingconfig():
    cfg = load_config()
    assert hasattr(cfg, "trading")
    assert isinstance(cfg.trading, TradingConfig)


def test_env_trading_venues_comma_separated(monkeypatch, tmp_path: Path):
    yaml_path = tmp_path / "empty.yaml"
    yaml_path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("POLYSCALPER_TRADING_VENUES", "polymarket,hyperliquid")
    cfg = load_config(yaml_path)
    assert cfg.trading.venues == ["polymarket", "hyperliquid"]


def test_env_trading_venues_strips_whitespace(monkeypatch, tmp_path: Path):
    yaml_path = tmp_path / "empty.yaml"
    yaml_path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("POLYSCALPER_TRADING_VENUES", " polymarket , hyperliquid ")
    cfg = load_config(yaml_path)
    assert cfg.trading.venues == ["polymarket", "hyperliquid"]


def test_invalid_venue_rejected(tmp_path: Path):
    p = tmp_path / "cfg.yaml"
    p.write_text(
        textwrap.dedent(
            """
            trading:
              venues: [binance]
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unknown trading venue"):
        load_config(p)


def test_empty_venues_rejected(tmp_path: Path):
    p = tmp_path / "cfg.yaml"
    p.write_text(
        textwrap.dedent(
            """
            trading:
              venues: []
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="non-empty"):
        load_config(p)


def test_duplicate_venues_deduplicated(tmp_path: Path):
    p = tmp_path / "cfg.yaml"
    p.write_text(
        textwrap.dedent(
            """
            trading:
              venues: [polymarket, polymarket]
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )
    cfg = load_config(p)
    assert cfg.trading.venues == ["polymarket"]


def test_env_override_invalid_venue(monkeypatch, tmp_path: Path):
    yaml_path = tmp_path / "empty.yaml"
    yaml_path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("POLYSCALPER_TRADING_VENUES", "polymarket,binance")
    with pytest.raises(ValueError, match="Unknown trading venue"):
        load_config(yaml_path)


def test_env_override_empty_after_split(monkeypatch, tmp_path: Path):
    yaml_path = tmp_path / "empty.yaml"
    yaml_path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("POLYSCALPER_TRADING_VENUES", "  ,  , ")
    with pytest.raises(ValueError, match="non-empty"):
        load_config(yaml_path)
