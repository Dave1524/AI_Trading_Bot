"""Integration tests for data pipeline latency (NFR-01: < 50ms)."""

import time

import pytest
from config.loader import load_config
from redis_layer.client import RedisClient

from data_pipeline.pipeline_agent import PipelineAgent
from data_pipeline.polymarket_client import MarketOddsData
from data_pipeline.price_feed_client import PriceFeedClient


@pytest.fixture
def mock_poly_fast():
    class MockPoly:
        def fetch_active_markets(self, limit=100, market_ids=None):
            return [
                MarketOddsData(
                    market_id="m1",
                    best_bid=0.5,
                    best_ask=0.52,
                    mid=0.51,
                    available_liquidity_usd=5000,
                    mid_price=0.51,
                    imbalance=0.5,
                    timestamp=time.time(),
                ),
            ]
    return MockPoly()


@pytest.fixture
def mock_price_fast():
    client = PriceFeedClient()
    client._set_price(time.time(), 42000.0)
    return client


def test_data_ingestion_latency_under_50ms(
    redis_client,
    default_config,
    mock_poly_fast,
    mock_price_fast,
):
    """NFR-01: Price feed ingestion + Redis write completes within 50ms (with mocks)."""
    agent = PipelineAgent(
        config=default_config,
        redis_client=redis_client,
        polymarket_client=mock_poly_fast,
        price_feed_client=mock_price_fast,
    )
    agent._initialize()
    try:
        start = time.perf_counter()
        agent.run_cycle()
        elapsed_ms = (time.perf_counter() - start) * 1000
        assert elapsed_ms < 50, f"Cycle took {elapsed_ms:.1f}ms, expected < 50ms"
    finally:
        agent._cleanup()
