"""Unit tests for Polymarket CLOB WebSocket client."""

import json
import time
from unittest.mock import MagicMock, patch

import pytest

from data_pipeline.clob_ws_client import ClobWsClient, _parse_price, _parse_timestamp, _price_from_level


class TestClobWsClientParsing:
    def test_parse_price_float(self):
        assert _parse_price(0.55) == 0.55

    def test_parse_price_string(self):
        assert _parse_price("0.62") == 0.62

    def test_parse_price_none(self):
        assert _parse_price(None) is None

    def test_parse_timestamp_ms(self):
        ts = _parse_timestamp("1766789469958")
        assert ts > 1e9

    def test_parse_timestamp_sec(self):
        ts = _parse_timestamp("1766789469")
        assert ts > 1e9

    def test_price_from_level_dict(self):
        assert _price_from_level({"price": "0.55"}) == 0.55

    def test_price_from_level_list(self):
        assert _price_from_level([0.52, "100"]) == 0.52


class TestClobWsClient:
    def test_get_odds_returns_none_when_no_data(self):
        client = ClobWsClient()
        assert client.get_odds("token_123") is None

    def test_handle_best_bid_ask_updates_odds(self):
        client = ClobWsClient()
        msg = {
            "event_type": "best_bid_ask",
            "asset_id": "token_abc",
            "best_bid": "0.73",
            "best_ask": "0.77",
            "timestamp": str(int(time.time() * 1000)),
        }
        client._handle_message(json.dumps(msg))
        odds = client.get_odds("token_abc")
        assert odds is not None
        assert odds.best_bid == 0.73
        assert odds.best_ask == 0.77
        assert odds.mid == pytest.approx(0.75)

    def test_handle_book_updates_odds(self):
        client = ClobWsClient()
        msg = {
            "event_type": "book",
            "asset_id": "token_xyz",
            "bids": [{"price": ".48", "size": "30"}, {"price": ".47", "size": "20"}],
            "asks": [{"price": ".52", "size": "25"}, {"price": ".53", "size": "60"}],
            "timestamp": str(int(time.time() * 1000)),
        }
        client._handle_message(json.dumps(msg))
        odds = client.get_odds("token_xyz")
        assert odds is not None
        assert odds.best_bid == 0.48
        assert odds.best_ask == 0.52
        assert odds.mid == pytest.approx(0.50)

    def test_handle_price_change_updates_odds(self):
        client = ClobWsClient()
        msg = {
            "event_type": "price_change",
            "timestamp": str(int(time.time() * 1000)),
            "price_changes": [
                {
                    "asset_id": "token_pc",
                    "best_bid": "0.60",
                    "best_ask": "0.64",
                },
            ],
        }
        client._handle_message(json.dumps(msg))
        odds = client.get_odds("token_pc")
        assert odds is not None
        assert odds.best_bid == 0.60
        assert odds.best_ask == 0.64

    def test_pong_ignored(self):
        client = ClobWsClient()
        client._handle_message("PONG")
        assert client.get_odds("any") is None

    def test_subscribe_unsubscribe_queue(self):
        client = ClobWsClient()
        client.subscribe(["t1", "t2"])
        with client._pending_lock:
            assert client._pending_subscribe == ["t1", "t2"]
        client.unsubscribe(["t1"])
        with client._pending_lock:
            assert client._pending_unsubscribe == ["t1"]

    def test_start_stop_no_connect(self):
        """start/stop do not raise; actual connect is in background thread."""
        client = ClobWsClient()
        client.start()
        assert client._thread is not None
        assert client._thread.is_alive()
        client.stop()
        assert client._thread is None
