"""Unit tests for pipeline-written Redis key schema (SPEC-000)."""

import json

import pytest
from redis_layer.keys import (
    market_odds,
    market_liquidity,
    price_feed,
    system_data_stale,
    KEY_REGISTRY,
)
from redis_layer.operations import RedisOperations


class TestPipelineKeySchema:
    """AC-03: Redis key pattern and type match SPEC-000 for pipeline-written keys."""

    def test_market_odds_hash_pattern(self):
        key = market_odds("m123")
        assert key == "market:m123:odds"
        assert "market:{id}:odds" in KEY_REGISTRY
        assert KEY_REGISTRY["market:{id}:odds"] == "hash"

    def test_market_liquidity_string_pattern(self):
        key = market_liquidity("m123")
        assert key == "market:m123:liquidity"
        assert "market:{id}:liquidity" in KEY_REGISTRY
        assert KEY_REGISTRY["market:{id}:liquidity"] == "string"

    def test_price_feed_sorted_set_pattern(self):
        key = price_feed("btc", "1m")
        assert key == "price:btc:1m"
        assert "price:{symbol}:{interval}" in KEY_REGISTRY
        assert KEY_REGISTRY["price:{symbol}:{interval}"] == "sorted_set"

    def test_system_data_stale_string_pattern(self):
        key = system_data_stale()
        assert key == "system:data_stale"
        assert "system:data_stale" in KEY_REGISTRY
        assert KEY_REGISTRY["system:data_stale"] == "string"

    def test_pipeline_writes_match_types(self, redis_ops):
        """Verify pipeline writes use correct Redis types."""
        redis_ops.hash_set(market_odds("m1"), {"best_bid": "0.5", "best_ask": "0.52"})
        redis_ops.string_set(market_liquidity("m1"), json.dumps({"available_liquidity_usd": 5000}))
        redis_ops.sorted_set_add(price_feed("btc", "1m"), {"42500.0": 1700000000.0})
        redis_ops.string_set(system_data_stale(), "0")

        assert redis_ops.hash_get(market_odds("m1")) == {"best_bid": "0.5", "best_ask": "0.52"}
        liq = redis_ops.string_get(market_liquidity("m1"))
        assert json.loads(liq)["available_liquidity_usd"] == 5000
        rng = redis_ops.sorted_set_range(price_feed("btc", "1m"), 0, 1e12)
        assert len(rng) == 1
        assert redis_ops.string_get(system_data_stale()) == "0"
