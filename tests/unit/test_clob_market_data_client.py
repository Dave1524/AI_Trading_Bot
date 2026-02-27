"""Unit tests for PR F: CLOB market-data client."""

from unittest.mock import patch

import pytest
from data_pipeline.clob_client import fetch_clob_odds, ClobOdds


class TestFetchClobOdds:
    def test_parses_book_response_array_format(self):
        """Bids/asks as [[price, size], ...]."""
        with patch("requests.get") as mock_get:
            mock_get.return_value.json.return_value = {
                "bids": [["0.55", "1000"], ["0.54", "500"]],
                "asks": [["0.57", "800"], ["0.58", "200"]],
            }
            mock_get.return_value.raise_for_status = lambda: None
            result = fetch_clob_odds("token_abc")
        assert result is not None
        assert result.best_bid == 0.55
        assert result.best_ask == 0.57
        assert result.mid == pytest.approx(0.56)

    def test_parses_book_response_dict_format(self):
        """Bids/asks as [{"price": "0.55", "size": "1000"}, ...]."""
        with patch("requests.get") as mock_get:
            mock_get.return_value.json.return_value = {
                "bids": [{"price": "0.52", "size": "1000"}],
                "asks": [{"price": "0.54", "size": "500"}],
            }
            mock_get.return_value.raise_for_status = lambda: None
            result = fetch_clob_odds("token_xyz")
        assert result is not None
        assert result.best_bid == 0.52
        assert result.best_ask == 0.54
        assert result.mid == pytest.approx(0.53)

    def test_returns_none_on_empty_book(self):
        with patch("requests.get") as mock_get:
            mock_get.return_value.json.return_value = {"bids": [], "asks": []}
            mock_get.return_value.raise_for_status = lambda: None
            result = fetch_clob_odds("token_empty")
        assert result is None

    def test_returns_none_on_http_error(self):
        import requests
        with patch("requests.get") as mock_get:
            mock_get.side_effect = requests.RequestException("timeout")
            result = fetch_clob_odds("token_fail")
        assert result is None
