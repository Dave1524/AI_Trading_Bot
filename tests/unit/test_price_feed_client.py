"""Unit tests for price feed client."""

import pytest
from data_pipeline.price_feed_client import PriceFeedClient, PricePoint


class TestPriceFeedClient:
    def test_initial_state(self):
        client = PriceFeedClient()
        assert client.last_price is None
        assert client.last_price_timestamp is None
        assert client.get_latest() is None

    def test_handle_message_kline_close(self):
        client = PriceFeedClient()
        msg = '{"e":"kline","k":{"T":1700000000000,"c":"42500.50","x":true}}'
        client._handle_message(msg)
        pt = client.get_latest()
        assert pt is not None
        assert pt.timestamp == 1700000000.0
        assert pt.price == 42500.50

    def test_handle_message_kline_not_closed_ignored(self):
        client = PriceFeedClient()
        msg = '{"e":"kline","k":{"T":1700000000000,"c":"42500.50","x":false}}'
        client._handle_message(msg)
        assert client.get_latest() is None

    def test_handle_message_non_kline_ignored(self):
        client = PriceFeedClient()
        msg = '{"e":"trade","p":"42500"}'
        client._handle_message(msg)
        assert client.get_latest() is None

    def test_handle_message_invalid_json(self):
        client = PriceFeedClient()
        client._handle_message("not json")
        assert client.get_latest() is None
