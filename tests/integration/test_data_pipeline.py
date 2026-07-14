"""Integration tests for data pipeline with mocked Gamma + price feed."""

import copy
import json
import time

import pytest
from config.loader import load_config
from redis_layer.client import RedisClient
from redis_layer.keys import market_odds, market_liquidity, price_feed, system_data_stale
from redis_layer.operations import RedisOperations

from unittest.mock import patch

from data_pipeline.pipeline_agent import PipelineAgent
from data_pipeline.polymarket_client import MarketOddsData
from data_pipeline.price_feed_client import PriceFeedClient, PricePoint


@pytest.fixture(autouse=True)
def _no_live_price_feed_thread():
    """Stop these pipeline tests from opening a real Binance WebSocket.

    Every test here passes a ``PriceFeedClient`` (pre-seeded via ``mock_price_feed``
    or empty) and calls ``agent._initialize()``, which does ``_multi_price_feed.start()``
    → a live ``wss://stream.binance.com`` thread. On geo-blocked CI that thread 451-floods
    and starves the runner (DOC-009 2026-07-14). The tests read the pre-seeded price via
    ``get_latest()``, never the live stream, so no-op the WS loop: ``start()`` spawns a
    thread that exits immediately, no socket opened. The conftest ``websockets.connect``
    guard is the belt; this is the braces (no thread at all).
    """
    with patch.object(PriceFeedClient, "_run_loop", lambda self: None):
        yield


@pytest.fixture
def pipeline_config_no_ws(default_config):
    """Config with CLOB WebSocket disabled for tests (avoids real WS connection)."""
    cfg = copy.deepcopy(default_config)
    cfg.data_pipeline.clob_ws_enabled = False
    return cfg


@pytest.fixture
def mock_polymarket_client():
    """Return markets data without hitting real API. Use recent timestamp for staleness."""
    now = time.time()
    class MockPoly:
        def fetch_current_live_markets(self, slug_prefixes=None, window_sec=300):
            return []

        def fetch_active_markets(self, limit=100, market_ids=None, slug_contains=None):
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


def test_polymarket_client_parses_clob_token_ids_from_json_string():
    """Gamma API returns clobTokenIds as JSON string; parse it for CLOB."""
    from data_pipeline.polymarket_client import PolymarketClient
    client = PolymarketClient()
    # Simulate Gamma response: clobTokenIds as string (real API behavior)
    m = {
        "conditionId": "0xabc123",
        "bestBid": 0.5,
        "bestAsk": 0.51,
        "outcomePrices": "0.505,0.495",
        "clobTokenIds": '["token_yes_123", "token_no_456"]',  # JSON string
        "slug": "test",
        "question": "Test?",
        "liquidity": 1000,
    }
    data = client._market_to_odds(m)
    assert data is not None
    assert data.token_id == "token_yes_123"


@pytest.fixture
def mock_polymarket_with_token_id():
    """Market with token_id for CLOB overlay (PR F)."""
    now = time.time()
    class MockPoly:
        def fetch_current_live_markets(self, slug_prefixes=None, window_sec=300):
            return []

        def fetch_active_markets(self, limit=100, market_ids=None, slug_contains=None):
            return [
                MarketOddsData(
                    market_id="cond_clob_1",
                    best_bid=0.50,
                    best_ask=0.52,
                    mid=0.51,
                    available_liquidity_usd=10000,
                    mid_price=0.51,
                    imbalance=0.51,
                    timestamp=now,
                    token_id="0xtoken_yes_123",
                    slug="btc-updown-5m",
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
    pipeline_config_no_ws,
    mock_polymarket_client,
    mock_price_feed,
):
    """Pipeline cycle writes market:*, price:*, system:data_stale."""
    agent = PipelineAgent(
        config=pipeline_config_no_ws,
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


def test_pipeline_clob_overlay_when_available(
    redis_client,
    pipeline_config_no_ws,
    mock_polymarket_with_token_id,
    mock_price_feed,
):
    """When CLOB WS returns data, Redis odds reflect CLOB values (WebSocket only, no REST)."""
    from data_pipeline.clob_client import ClobOdds
    from data_pipeline.clob_ws_client import ClobWsClient

    class MockClobWs(ClobWsClient):
        def start(self):
            pass

        def stop(self):
            pass

        def get_odds(self, token_id):
            if token_id == "0xtoken_yes_123":
                return ClobOdds(best_bid=0.62, best_ask=0.64, mid=0.63, timestamp=time.time())
            return None

    cfg = copy.deepcopy(pipeline_config_no_ws)
    cfg.data_pipeline.clob_ws_enabled = True
    mock_ws = MockClobWs()
    agent = PipelineAgent(
        config=cfg,
        redis_client=redis_client,
        polymarket_client=mock_polymarket_with_token_id,
        price_feed_client=mock_price_feed,
        clob_ws_client=mock_ws,
    )
    agent._initialize()
    try:
        agent.run_cycle()
    finally:
        agent._cleanup()

    ops = RedisOperations(redis_client)
    odds = ops.hash_get(market_odds("cond_clob_1"))
    assert float(odds["best_bid"]) == 0.62
    assert float(odds["best_ask"]) == 0.64
    assert float(odds["mid"]) == 0.63


def test_pipeline_gamma_fallback_when_clob_spread_too_wide(
    redis_client,
    pipeline_config_no_ws,
    mock_polymarket_with_token_id,
    mock_price_feed,
):
    """When CLOB WS returns edge-of-book (0.01/0.99), use Gamma instead."""
    from data_pipeline.clob_client import ClobOdds
    from data_pipeline.clob_ws_client import ClobWsClient

    class MockClobWs(ClobWsClient):
        def start(self):
            pass

        def stop(self):
            pass

        def get_odds(self, token_id):
            if token_id == "0xtoken_yes_123":
                return ClobOdds(best_bid=0.01, best_ask=0.99, mid=0.5, timestamp=0)
            return None

    cfg = copy.deepcopy(pipeline_config_no_ws)
    cfg.data_pipeline.clob_ws_enabled = True
    mock_ws = MockClobWs()
    agent = PipelineAgent(
        config=cfg,
        redis_client=redis_client,
        polymarket_client=mock_polymarket_with_token_id,
        price_feed_client=mock_price_feed,
        clob_ws_client=mock_ws,
    )
    agent._initialize()
    try:
        agent.run_cycle()
    finally:
        agent._cleanup()

    ops = RedisOperations(redis_client)
    odds = ops.hash_get(market_odds("cond_clob_1"))
    assert float(odds["best_bid"]) == 0.50
    assert float(odds["best_ask"]) == 0.52
    assert float(odds["mid"]) == 0.51


def test_pipeline_gamma_fallback_when_clob_fails(
    redis_client,
    pipeline_config_no_ws,
    mock_polymarket_with_token_id,
    mock_price_feed,
):
    """When CLOB WS has no data (or WS disabled), Redis odds use Gamma values."""
    agent = PipelineAgent(
        config=pipeline_config_no_ws,
        redis_client=redis_client,
        polymarket_client=mock_polymarket_with_token_id,
        price_feed_client=mock_price_feed,
    )
    agent._initialize()
    try:
        agent.run_cycle()
    finally:
        agent._cleanup()

    ops = RedisOperations(redis_client)
    odds = ops.hash_get(market_odds("cond_clob_1"))
    assert float(odds["best_bid"]) == 0.50
    assert float(odds["best_ask"]) == 0.52
    assert float(odds["mid"]) == 0.51


def test_pipeline_not_stale_when_no_price(
    redis_client,
    pipeline_config_no_ws,
    mock_polymarket_client,
):
    """Price feed is optional — missing price data does NOT mark system stale."""
    empty_price_feed = PriceFeedClient()

    agent = PipelineAgent(
        config=pipeline_config_no_ws,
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
    assert ops.string_get(system_data_stale()) == "0"


def test_pipeline_clob_ws_only_used_for_odds(
    redis_client,
    pipeline_config_no_ws,
    mock_polymarket_with_token_id,
    mock_price_feed,
):
    """When CLOB WS client returns odds, use them (WebSocket only, no REST fallback)."""
    from data_pipeline.clob_client import ClobOdds
    from data_pipeline.clob_ws_client import ClobWsClient

    class MockClobWs(ClobWsClient):
        def start(self):
            pass

        def stop(self):
            pass

        def get_odds(self, token_id):
            if token_id == "0xtoken_yes_123":
                return ClobOdds(best_bid=0.70, best_ask=0.72, mid=0.71, timestamp=time.time())
            return None

    cfg = copy.deepcopy(pipeline_config_no_ws)
    cfg.data_pipeline.clob_ws_enabled = True
    mock_ws = MockClobWs()
    agent = PipelineAgent(
        config=cfg,
        redis_client=redis_client,
        polymarket_client=mock_polymarket_with_token_id,
        price_feed_client=mock_price_feed,
        clob_ws_client=mock_ws,
    )
    agent._initialize()
    try:
        agent.run_cycle()
    finally:
        agent._cleanup()

    ops = RedisOperations(redis_client)
    odds = ops.hash_get(market_odds("cond_clob_1"))
    assert float(odds["best_bid"]) == 0.70
    assert float(odds["best_ask"]) == 0.72


def test_pipeline_enable_order_book_false_uses_gamma_only(
    redis_client,
    pipeline_config_no_ws,
    mock_price_feed,
):
    """When enable_order_book=False, skip CLOB fetch and use Gamma odds."""
    now = time.time()
    market_no_clob = MarketOddsData(
        market_id="cond_no_clob",
        best_bid=0.45,
        best_ask=0.48,
        mid=0.465,
        available_liquidity_usd=5000,
        mid_price=0.465,
        imbalance=0.47,
        timestamp=now,
        token_id="token_yes",
        enable_order_book=False,
    )

    class MockPoly:
        def fetch_current_live_markets(self, slug_prefixes=None, window_sec=300):
            return []

        def fetch_active_markets(self, limit=100, market_ids=None, slug_contains=None):
            return [market_no_clob]

    agent = PipelineAgent(
        config=pipeline_config_no_ws,
        redis_client=redis_client,
        polymarket_client=MockPoly(),
        price_feed_client=mock_price_feed,
    )
    agent._initialize()
    try:
        agent.run_cycle()
    finally:
        agent._cleanup()

    ops = RedisOperations(redis_client)
    odds = ops.hash_get(market_odds("cond_no_clob"))
    assert float(odds["best_bid"]) == 0.45
    assert float(odds["best_ask"]) == 0.48
