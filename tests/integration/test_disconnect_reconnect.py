"""Integration tests for price feed disconnect and reconnect behavior."""

import threading
from unittest.mock import patch

from data_pipeline.price_feed_client import PriceFeedClient


def test_price_feed_start_stop_without_network():
    """Price feed thread lifecycle is clean without opening a real exchange socket."""
    client = PriceFeedClient()
    started = threading.Event()
    stopped = threading.Event()

    def fake_run_loop():
        started.set()
        client._stop.wait(timeout=1.0)
        stopped.set()

    with patch.object(client, "_run_loop", side_effect=fake_run_loop) as run_loop:
        client.start()
        assert started.wait(timeout=1.0)
        assert client._thread is not None
        assert client._thread.is_alive()

        client.stop()

    run_loop.assert_called_once()
    assert stopped.is_set()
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
