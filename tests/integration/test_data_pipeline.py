"""Integration tests for data pipeline with mocked Gamma + price feed."""

import json
import time
from unittest.mock import patch, MagicMock

import pytest
from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import market_odds, market_liquidity, price_feed, system_data_stale
from redis_layer.operations import RedisOperations

from data_pipeline.pipeline_agent import PipelineAgent
from data_pipeline.polymarket_client import MarketOddsData
from data_pipeline.price_feed_client import PriceFeedClient, PricePoint


@pytest.fixture
def mock_polymarket_client():
    """Return markets data without hitting real API. Use recent timestamp for staleness."""
    now = time.time()
    class MockPoly:
        def fetch_active_markets(self, limit=100, market_ids=None):
            return [
                MarketOddsData(
                    market_id="cond_test_1",
                    best_bid=0.55,
                    best_ask=0.58,
                    mid=0.565,
                    available_liquidity_usd=10000,
                    mid_price=0.565,
                    imbalance=0.55,
                    timestamp=now,
                ),
            ]
    return MockPoly()


@pytest.fixture
def mock_price_feed():
    """Price feed that already has latest price. Use recent timestamp for staleness."""
    client = PriceFeedClient()
    client._set_price(time.time(), 42500.0)
    return client


def test_pipeline_writes_correct_keys(
    redis_client,
    default_config,
    mock_polymarket_client,
    mock_price_feed,
):
    """Pipeline cycle writes market:*, price:*, system:data_stale."""
    agent = PipelineAgent(
        config=default_config,
        redis_client=redis_client,
        polymarket_client=mock_polymarket_client,
        price_feed_client=mock_price_feed,
    )
    agent._initialize()
    try:
        agent.run_cycle()
    finally:
        agent._cleanup()

    ops = RedisOperations(redis_client)
    # Market odds
    odds = ops.hash_get(market_odds("cond_test_1"))
    assert odds["best_bid"] == "0.55"
    assert odds["best_ask"] == "0.58"
    assert "mid" in odds

    # Market liquidity
    liq_raw = ops.string_get(market_liquidity("cond_test_1"))
    liq = json.loads(liq_raw)
    assert liq["available_liquidity_usd"] == 10000
    assert liq["mid_price"] == 0.565

    # Price feed
    rng = ops.sorted_set_range(price_feed("btc", "1m"), 0, 1e12)
    assert len(rng) >= 1

    # Staleness (fresh data)
    assert ops.string_get(system_data_stale()) == "0"


def test_pipeline_sets_stale_when_no_price(
    redis_client,
    default_config,
    mock_polymarket_client,
):
    """When price feed has no data, system:data_stale = 1."""
    empty_price_feed = PriceFeedClient()

    agent = PipelineAgent(
        config=default_config,
        redis_client=redis_client,
        polymarket_client=mock_polymarket_client,
        price_feed_client=empty_price_feed,
    )
    agent._initialize()
    try:
        agent.run_cycle()
    finally:
        agent._cleanup()

    ops = RedisOperations(redis_client)
    assert ops.string_get(system_data_stale()) == "1"
