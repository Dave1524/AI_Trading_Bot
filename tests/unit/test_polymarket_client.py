"""Unit tests for Polymarket Gamma API client."""

from unittest.mock import patch, MagicMock

import pytest
from data_pipeline.polymarket_client import (
    PolymarketClient,
    MarketOddsData,
    _parse_outcome_prices,
    _liquidity_from_market,
)


class TestParseOutcomePrices:
    def test_parse_comma_separated(self):
        assert _parse_outcome_prices("0.65,0.35") == (0.65, 0.35)

    def test_parse_json_array(self):
        assert _parse_outcome_prices('["0.7","0.3"]') == (0.7, 0.3)

    def test_parse_single_value(self):
        yes_p, no_p = _parse_outcome_prices("0.6")
        assert yes_p == 0.6
        assert abs(no_p - 0.4) < 0.001

    def test_parse_none(self):
        assert _parse_outcome_prices(None) == (0.5, 0.5)

    def test_parse_empty(self):
        assert _parse_outcome_prices("") == (0.5, 0.5)

    def test_parse_invalid(self):
        assert _parse_outcome_prices("invalid") == (0.5, 0.5)


class TestLiquidityFromMarket:
    def test_liquidity_num(self):
        assert _liquidity_from_market({"liquidityNum": 10000}) == 10000.0

    def test_liquidity_clob(self):
        assert _liquidity_from_market({"liquidityClob": 5000}) == 5000.0

    def test_liquidity_string(self):
        assert _liquidity_from_market({"liquidity": "7500"}) == 7500.0

    def test_fallback_zero(self):
        assert _liquidity_from_market({}) == 0.0


class TestPolymarketClient:
    def test_market_to_odds_best_bid_ask(self):
        client = PolymarketClient(base_url="http://mock")
        m = {
            "conditionId": "cond123",
            "bestBid": 0.55,
            "bestAsk": 0.58,
            "liquidityNum": 12000,
        }
        data = client._market_to_odds(m)
        assert data is not None
        assert data.market_id == "cond123"
        assert data.best_bid == 0.55
        assert data.best_ask == 0.58
        assert data.mid == pytest.approx(0.565)
        assert data.available_liquidity_usd == 12000

    def test_market_to_odds_outcome_prices_fallback(self):
        client = PolymarketClient(base_url="http://mock")
        m = {
            "conditionId": "cond456",
            "outcomePrices": "0.62,0.38",
            "liquidityClob": 8000,
        }
        data = client._market_to_odds(m)
        assert data is not None
        assert data.market_id == "cond456"
        assert data.mid == pytest.approx(0.62)
        assert data.available_liquidity_usd == 8000

    def test_market_to_odds_missing_id_returns_none(self):
        client = PolymarketClient(base_url="http://mock")
        m = {"bestBid": 0.5, "bestAsk": 0.52}
        assert client._market_to_odds(m) is None

    def test_market_to_odds_enable_order_book_true_by_default(self):
        client = PolymarketClient(base_url="http://mock")
        m = {
            "conditionId": "c1",
            "bestBid": 0.5,
            "bestAsk": 0.52,
            "liquidityNum": 1000,
        }
        data = client._market_to_odds(m)
        assert data is not None
        assert data.enable_order_book is True

    def test_market_to_odds_enable_order_book_false(self):
        client = PolymarketClient(base_url="http://mock")
        m = {
            "conditionId": "c1",
            "bestBid": 0.5,
            "bestAsk": 0.52,
            "liquidityNum": 1000,
            "enableOrderBook": False,
        }
        data = client._market_to_odds(m)
        assert data is not None
        assert data.enable_order_book is False

    def test_market_to_odds_enable_order_book_string_true(self):
        client = PolymarketClient(base_url="http://mock")
        m = {
            "conditionId": "c1",
            "bestBid": 0.5,
            "bestAsk": 0.52,
            "liquidityNum": 1000,
            "enableOrderBook": "true",
        }
        data = client._market_to_odds(m)
        assert data is not None
        assert data.enable_order_book is True

    @patch("data_pipeline.polymarket_client.requests.get")
    def test_fetch_active_markets_mock(self, mock_get):
        mock_get.return_value.json.return_value = [
            {
                "id": "ev1",
                "markets": [
                    {
                        "conditionId": "m1",
                        "bestBid": 0.6,
                        "bestAsk": 0.62,
                        "liquidityNum": 5000,
                    },
                ],
            },
        ]
        mock_get.return_value.raise_for_status = MagicMock()

        client = PolymarketClient(base_url="http://mock")
        result = client.fetch_active_markets(limit=10)
        assert len(result) == 1
        assert result[0].market_id == "m1"
        assert result[0].best_bid == 0.6
        assert result[0].best_ask == 0.62
        assert result[0].available_liquidity_usd == 5000
