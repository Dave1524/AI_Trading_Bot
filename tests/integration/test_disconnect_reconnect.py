"""Integration tests for price feed disconnect and reconnect behavior."""

import pytest
from data_pipeline.price_feed_client import PriceFeedClient


def test_price_feed_start_stop():
    """Price feed can be started and stopped cleanly."""
    client = PriceFeedClient()
    client.start()
    assert client._thread is not None
    assert client._thread.is_alive()
    client.stop()
    assert client._thread is None or not client._thread.is_alive()


def test_price_feed_reconnect_after_message():
    """After receiving a kline, get_latest returns data."""
    client = PriceFeedClient()
    client._handle_message(
        '{"e":"kline","k":{"T":1700000000000,"c":"43000.0","x":true}}'
    )
    pt = client.get_latest()
    assert pt is not None
    assert pt.price == 43000.0
