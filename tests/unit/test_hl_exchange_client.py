"""Unit tests for HLExchangeClient — HL-PR-17.

All HTTP calls are mocked; no real network traffic.
"""
from __future__ import annotations

import os
import time
from unittest.mock import MagicMock, patch
import pytest
import fakeredis

from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from domain.types import Side
from domain.events import OrderAck
from execution.errors import RetryableError, RejectError
from execution.nonce import NonceAllocator
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.meta import AssetConfig, HLMeta
from venues.hyperliquid.exchange_client import HLExchangeClient


TESTNET_CONFIG = HLConfig(
    mainnet_api="https://api.hyperliquid.xyz/info",
    testnet_api="https://api.hyperliquid-testnet.xyz/info",
    mainnet_ws="wss://api.hyperliquid.xyz/ws",
    testnet_ws="wss://api.hyperliquid-testnet.xyz/ws",
    testnet=True,
    symbols=["BTC", "ETH"],
)

MAINNET_CONFIG = HLConfig(
    mainnet_api="https://api.hyperliquid.xyz/info",
    testnet_api="https://api.hyperliquid-testnet.xyz/info",
    mainnet_ws="wss://api.hyperliquid.xyz/ws",
    testnet_ws="wss://api.hyperliquid-testnet.xyz/ws",
    testnet=False,
    symbols=["BTC"],
)

_SAMPLE_META = HLMeta({
    "BTC": AssetConfig(
        symbol="BTC", asset_id=0, tick_size=0.1, lot_size=0.001, decimals=3, min_notional=10.0
    ),
    "ETH": AssetConfig(
        symbol="ETH", asset_id=1, tick_size=0.01, lot_size=0.01, decimals=2, min_notional=10.0
    ),
})

PRIVATE_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"


@pytest.fixture
def nonce_alloc():
    server = fakeredis.FakeServer()
    client = RedisClient.__new__(RedisClient)
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    ops = RedisOperations(client)
    return NonceAllocator(ops)


@pytest.fixture
def hl_client(nonce_alloc):
    return HLExchangeClient(
        config=TESTNET_CONFIG,
        private_key=PRIVATE_KEY,
        nonce_allocator=nonce_alloc,
        meta=_SAMPLE_META,
    )


class TestTestnetGuard:
    def test_testnet_config_allowed(self, nonce_alloc):
        # Should not raise
        client = HLExchangeClient(
            config=TESTNET_CONFIG,
            private_key=PRIVATE_KEY,
            nonce_allocator=nonce_alloc,
            meta=_SAMPLE_META,
        )
        assert client is not None

    def test_mainnet_config_raises_without_env_var(self, nonce_alloc):
        env = {k: v for k, v in os.environ.items() if k != "HYPERLIQUID_ALLOW_MAINNET"}
        with patch.dict(os.environ, env, clear=True):
            with pytest.raises(ValueError, match="HYPERLIQUID_ALLOW_MAINNET"):
                HLExchangeClient(
                    config=MAINNET_CONFIG,
                    private_key=PRIVATE_KEY,
                    nonce_allocator=nonce_alloc,
                    meta=_SAMPLE_META,
                )

    def test_mainnet_config_allowed_with_env_var(self, nonce_alloc):
        with patch.dict(os.environ, {"HYPERLIQUID_ALLOW_MAINNET": "1"}):
            client = HLExchangeClient(
                config=MAINNET_CONFIG,
                private_key=PRIVATE_KEY,
                nonce_allocator=nonce_alloc,
                meta=_SAMPLE_META,
            )
            assert client is not None


class TestPlaceOrder:
    def _ok_response(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "status": "ok",
            "response": {
                "type": "order",
                "data": {
                    "statuses": [{"resting": {"oid": 12345}}]
                },
            },
        }
        return mock_resp

    def test_stop_trigger_order_encodes_trigger_in_payload(self, hl_client):
        # SPEC-009 S8.1: a stop-market reduce-only places a trigger order with the
        # verified HL wire encoding {"trigger": {triggerPx, isMarket, tpsl}}.
        with patch("venues.hyperliquid.exchange_client.requests.post") as mock_post:
            mock_post.return_value = self._ok_response()
            hl_client.place_order(
                symbol="BTC", side=Side.SHORT, size=0.001, price=97_500.0,
                order_type="Market", reduce_only=True,
                trigger_px=97_500.0, tpsl="sl", is_market=True,
            )
        order_spec = mock_post.call_args.kwargs["json"]["action"]["orders"][0]
        assert order_spec["t"] == {
            "trigger": {"triggerPx": "97500.0", "isMarket": True, "tpsl": "sl"}
        }
        assert order_spec["r"] is True  # reduce_only protective exit

    def test_tp_trigger_order_encodes_tpsl_tp(self, hl_client):
        with patch("venues.hyperliquid.exchange_client.requests.post") as mock_post:
            mock_post.return_value = self._ok_response()
            hl_client.place_order(
                "BTC", Side.SHORT, 0.001, 98_000.0,
                trigger_px=98_000.0, tpsl="tp", is_market=True,
            )
        order_spec = mock_post.call_args.kwargs["json"]["action"]["orders"][0]
        assert order_spec["t"]["trigger"]["tpsl"] == "tp"

    def test_plain_order_unchanged_no_trigger_field(self, hl_client):
        with patch("venues.hyperliquid.exchange_client.requests.post") as mock_post:
            mock_post.return_value = self._ok_response()
            hl_client.place_order("BTC", Side.LONG, 0.001, 50_000.0)
        order_spec = mock_post.call_args.kwargs["json"]["action"]["orders"][0]
        assert order_spec["t"] == {"limit": {"tif": "Gtc"}}

    def test_place_order_calls_post(self, hl_client):
        with patch("venues.hyperliquid.exchange_client.requests.post") as mock_post:
            mock_post.return_value = self._ok_response()
            ack = hl_client.place_order(
                symbol="BTC",
                side=Side.LONG,
                size=0.001,
                price=50000.0,
            )
        mock_post.assert_called_once()
        assert isinstance(ack, OrderAck)
        assert ack.market == "BTC"
        assert ack.side == Side.LONG

    def test_place_order_uses_testnet_url(self, hl_client):
        with patch("venues.hyperliquid.exchange_client.requests.post") as mock_post:
            mock_post.return_value = self._ok_response()
            hl_client.place_order("BTC", Side.LONG, 0.001, 50000.0)

        call_args = mock_post.call_args
        url = call_args.args[0] if call_args.args else call_args.kwargs.get("url", "")
        assert "testnet" in url

    def test_place_order_rejected_response_returns_rejected_ack(self, hl_client):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "status": "ok",
            "response": {
                "type": "order",
                "data": {
                    "statuses": [{"error": "Order would immediately match"}]
                },
            },
        }
        with patch("venues.hyperliquid.exchange_client.requests.post", return_value=mock_resp):
            ack = hl_client.place_order("BTC", Side.LONG, 0.001, 50000.0)
        assert ack.status == "rejected"

    def test_cloid_auto_generated_if_none(self, hl_client):
        """Each place_order call should generate a unique cloid when none provided."""
        with patch("venues.hyperliquid.exchange_client.requests.post") as mock_post:
            mock_post.return_value = self._ok_response()
            hl_client.place_order("BTC", Side.LONG, 0.001, 50000.0)
            hl_client.place_order("BTC", Side.LONG, 0.001, 50000.0)

        calls = mock_post.call_args_list
        payload0 = calls[0].kwargs.get("json", calls[0].args[1] if len(calls[0].args) > 1 else {})
        payload1 = calls[1].kwargs.get("json", calls[1].args[1] if len(calls[1].args) > 1 else {})
        cloid0 = payload0["action"]["orders"][0].get("cloid")
        cloid1 = payload1["action"]["orders"][0].get("cloid")
        assert cloid0 != cloid1


class TestHttpErrorClassification:
    def test_5xx_raises_retryable_error(self, hl_client):
        mock_resp = MagicMock()
        mock_resp.status_code = 503
        mock_resp.text = "Service Unavailable"
        with patch("venues.hyperliquid.exchange_client.requests.post", return_value=mock_resp):
            with pytest.raises(RetryableError):
                hl_client.place_order("BTC", Side.LONG, 0.001, 50000.0)

    def test_4xx_raises_reject_error(self, hl_client):
        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_resp.text = "Bad Request"
        with patch("venues.hyperliquid.exchange_client.requests.post", return_value=mock_resp):
            with pytest.raises(RejectError):
                hl_client.place_order("BTC", Side.LONG, 0.001, 50000.0)


class TestCancelOrder:
    def test_cancel_order_returns_true_on_success(self, hl_client):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "ok", "response": {"type": "cancel", "data": {"statuses": ["success"]}}}
        with patch("venues.hyperliquid.exchange_client.requests.post", return_value=mock_resp):
            result = hl_client.cancel_order("BTC", "12345")
        assert result is True

    def test_cancel_order_returns_false_on_error_status(self, hl_client):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"status": "ok", "response": {"type": "cancel", "data": {"statuses": [{"error": "order not found"}]}}}
        with patch("venues.hyperliquid.exchange_client.requests.post", return_value=mock_resp):
            result = hl_client.cancel_order("BTC", "99999")
        assert result is False


class TestEncodeOrderType:
    """_encode_order_type static method: Market→Ioc, PostOnly→Alo, default→Gtc."""

    def test_market_encodes_as_ioc(self):
        assert HLExchangeClient._encode_order_type("Market") == {"limit": {"tif": "Ioc"}}

    def test_post_only_encodes_as_alo(self):
        # Add-Liquidity-Only: rejected if it would cross (not filled as taker)
        assert HLExchangeClient._encode_order_type("PostOnly") == {"limit": {"tif": "Alo"}}

    def test_default_encodes_as_gtc(self):
        assert HLExchangeClient._encode_order_type("Limit") == {"limit": {"tif": "Gtc"}}
        assert HLExchangeClient._encode_order_type("") == {"limit": {"tif": "Gtc"}}


class TestCancelAll:
    def test_cancel_all_returns_count(self, hl_client):
        """cancel_all with no symbol returns count of cancellations attempted."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "status": "ok",
            "response": {"type": "cancel", "data": {"statuses": ["success", "success"]}},
        }
        with patch("venues.hyperliquid.exchange_client.requests.post", return_value=mock_resp):
            count = hl_client.cancel_all()
        assert isinstance(count, int)
