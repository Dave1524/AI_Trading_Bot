"""Unit tests for HL-PR-02: Hyperliquid meta bootstrap."""

import pytest
from unittest.mock import patch, MagicMock

import requests as _requests

from venues.hyperliquid.meta import load_meta
from venues.hyperliquid.config import HLConfig, load_hl_config


_FIXTURE_META = {
    "universe": [
        {"name": "BTC", "szDecimals": 5, "maxLeverage": 50},
        {"name": "ETH", "szDecimals": 4, "maxLeverage": 50},
    ]
}


@pytest.fixture
def mock_resp():
    m = MagicMock()
    m.json.return_value = _FIXTURE_META
    m.raise_for_status.return_value = None
    return m


@pytest.fixture
def hl_meta(mock_resp):
    with patch("venues.hyperliquid.meta.requests.post", return_value=mock_resp):
        return load_meta("https://api.hyperliquid.xyz/info")


# --- AssetConfig parsing ---

def test_btc_asset_id(hl_meta):
    assert hl_meta.get("BTC").asset_id == 0


def test_btc_lot_size(hl_meta):
    assert hl_meta.get("BTC").lot_size == pytest.approx(10 ** -5)


def test_btc_decimals(hl_meta):
    assert hl_meta.get("BTC").decimals == 5


def test_eth_asset_id(hl_meta):
    assert hl_meta.get("ETH").asset_id == 1


def test_eth_decimals(hl_meta):
    assert hl_meta.get("ETH").decimals == 4


def test_default_min_notional(hl_meta):
    assert hl_meta.get("BTC").min_notional == 10.0


def test_unknown_symbol_raises_key_error(hl_meta):
    with pytest.raises(KeyError):
        hl_meta.get("UNKNOWN")


# --- load_meta behaviour ---

def test_load_meta_calls_post_twice(mock_resp):
    # load_meta now makes two calls: one for "meta" and one for "allMids"
    with patch("venues.hyperliquid.meta.requests.post", return_value=mock_resp) as mock_post:
        load_meta("https://api.hyperliquid.xyz/info")
    assert mock_post.call_count == 2


def test_load_meta_raises_on_request_exception():
    with patch(
        "venues.hyperliquid.meta.requests.post",
        side_effect=_requests.RequestException("timeout"),
    ):
        with pytest.raises(RuntimeError):
            load_meta("https://api.hyperliquid.xyz/info")


def test_load_meta_raises_on_missing_universe_key():
    m = MagicMock()
    m.json.return_value = {"other": "data"}
    m.raise_for_status.return_value = None
    with patch("venues.hyperliquid.meta.requests.post", return_value=m):
        with pytest.raises(RuntimeError, match="universe"):
            load_meta("https://api.hyperliquid.xyz/info")


def test_load_meta_raises_on_http_error():
    m = MagicMock()
    m.raise_for_status.side_effect = _requests.HTTPError("503")
    with patch("venues.hyperliquid.meta.requests.post", return_value=m):
        with pytest.raises(RuntimeError):
            load_meta("https://api.hyperliquid.xyz/info")


# --- HLConfig ---

def test_load_hl_config_testnet_is_false():
    """Config has testnet=False (mainnet) to ensure candle/activeAssetCtx data is available.

    Was previously testnet=True; changed because testnet does not deliver candle
    or activeAssetCtx streams reliably. Paper mode is enforced at the agent level,
    not via testnet routing.
    """
    cfg = load_hl_config("config/hyperliquid.yaml")
    assert cfg.testnet is False


def test_load_hl_config_has_symbols():
    cfg = load_hl_config("config/hyperliquid.yaml")
    assert "BTC" in cfg.symbols
    assert "ETH" in cfg.symbols


def test_api_url_mainnet_when_testnet_false():
    cfg = HLConfig(
        mainnet_api="https://mainnet/info",
        testnet_api="https://testnet/info",
        mainnet_ws="wss://mainnet/ws",
        testnet_ws="wss://testnet/ws",
        testnet=False,
        symbols=["BTC"],
    )
    assert cfg.api_url == "https://mainnet/info"


def test_api_url_testnet_when_testnet_true():
    cfg = HLConfig(
        mainnet_api="https://mainnet/info",
        testnet_api="https://testnet/info",
        mainnet_ws="wss://mainnet/ws",
        testnet_ws="wss://testnet/ws",
        testnet=True,
        symbols=["BTC"],
    )
    assert cfg.api_url == "https://testnet/info"


def test_ws_url_mainnet_when_testnet_false():
    cfg = HLConfig(
        mainnet_api="https://mainnet/info",
        testnet_api="https://testnet/info",
        mainnet_ws="wss://mainnet/ws",
        testnet_ws="wss://testnet/ws",
        testnet=False,
        symbols=["BTC"],
    )
    assert cfg.ws_url == "wss://mainnet/ws"


def test_ws_url_testnet_when_testnet_true():
    cfg = HLConfig(
        mainnet_api="https://mainnet/info",
        testnet_api="https://testnet/info",
        mainnet_ws="wss://mainnet/ws",
        testnet_ws="wss://testnet/ws",
        testnet=True,
        symbols=["BTC"],
    )
    assert cfg.ws_url == "wss://testnet/ws"


# --- HLMeta.all_symbols ---

def test_all_symbols_sorted(hl_meta):
    syms = hl_meta.all_symbols()
    assert syms == sorted(syms)
    assert "BTC" in syms
    assert "ETH" in syms
