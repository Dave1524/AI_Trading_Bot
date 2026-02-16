"""Integration tests for Technical Analyst agent (SPEC-002): Redis read/write, latency, cost."""

import json
import pytest
import pandas as pd

from agents import TechnicalAnalystAgent
from config.loader import load_config
from redis_layer.keys import price_feed, market_odds, market_liquidity, signal_ta, system_data_stale
from contracts import StrategySignal


class TestTARedisReadWrite:
    """TA reads price/odds from Redis and writes signal:ta:{market_id}."""

    def test_ta_reads_redis_writes_signal(self, redis_client, redis_ops, default_config):
        """TA reads price/odds, writes signal to Redis with correct schema."""
        # Populate price series (sorted set: member=price, score=timestamp)
        price_key = price_feed("btc", "1m")
        for i in range(50):
            redis_ops.sorted_set_add(price_key, {str(95000.0 + i * 10): float(1700000000 + i)})
        redis_ops.string_set(system_data_stale(), "0")

        market_id = "test_market_1"
        redis_ops.hash_set(market_odds(market_id), {
            "best_bid": "0.48",
            "best_ask": "0.52",
            "mid": "0.50",
            "timestamp": "1700000050",
        })
        redis_ops.string_set(market_liquidity(market_id), json.dumps({
            "mid_price": 0.5,
            "available_liquidity_usd": 10000.0,
            "depth_bps": 50.0,
            "imbalance": 0.5,
        }))

        default_config.data_pipeline.market_ids = [market_id]
        agent = TechnicalAnalystAgent(default_config, redis_client)
        agent._initialize()
        agent.run_cycle()

        key = signal_ta(market_id)
        data = redis_ops.hash_get(key)
        assert data, "TA should write signal:ta:{market_id}"
        signal = StrategySignal.from_redis_hash(data)
        assert signal.direction in ("YES", "NO")
        assert 0 <= signal.probability <= 1
        assert 0 <= signal.confidence <= 1
        assert "ta_baseline" in signal.tags
        assert signal.setup_id == "ta_baseline"
        assert signal.expected_edge_bps is not None
        assert signal.ev_after_costs_bps == signal.expected_edge_bps - signal.expected_cost_bps

    def test_ta_latency_budget(self, redis_client, redis_ops, default_config):
        """TA completes cycle within 100ms for configured indicator set."""
        import time
        price_key = price_feed("btc", "1m")
        for i in range(100):
            redis_ops.sorted_set_add(price_key, {str(96000.0 + i * 5): float(1700000000 + i)})
        redis_ops.string_set(system_data_stale(), "0")
        market_id = "latency_market"
        default_config.data_pipeline.market_ids = [market_id]
        redis_ops.hash_set(market_odds(market_id), {
            "best_bid": "0.45", "best_ask": "0.55", "mid": "0.50", "timestamp": "1700000100",
        })
        redis_ops.string_set(market_liquidity(market_id), json.dumps({
            "mid_price": 0.5, "available_liquidity_usd": 20000.0, "depth_bps": 40.0, "imbalance": 0.5,
        }))

        agent = TechnicalAnalystAgent(default_config, redis_client)
        agent._initialize()
        t0 = time.perf_counter()
        agent.run_cycle()
        elapsed_ms = (time.perf_counter() - t0) * 1000
        # Allow 200ms in CI; NFR-01 target is 100ms
        assert elapsed_ms < 200, f"TA cycle took {elapsed_ms:.1f}ms (target <100ms)"

    def test_ta_cost_model_integration(self, redis_client, redis_ops, default_config):
        """expected_cost_bps populated from cost model when book valid."""
        price_key = price_feed("btc", "1m")
        for i in range(50):
            redis_ops.sorted_set_add(price_key, {str(97000.0 + i): float(1700000000 + i)})
        redis_ops.string_set(system_data_stale(), "0")
        market_id = "cost_market"
        default_config.data_pipeline.market_ids = [market_id]
        redis_ops.hash_set(market_odds(market_id), {
            "best_bid": "0.46", "best_ask": "0.54", "mid": "0.50", "timestamp": "1700000050",
        })
        redis_ops.string_set(market_liquidity(market_id), json.dumps({
            "mid_price": 0.5, "available_liquidity_usd": 50000.0, "depth_bps": 30.0, "imbalance": 0.52,
        }))

        agent = TechnicalAnalystAgent(default_config, redis_client)
        agent._initialize()
        agent.run_cycle()

        data = redis_ops.hash_get(signal_ta(market_id))
        assert data
        signal = StrategySignal.from_redis_hash(data)
        # Cost model should have returned valid output (maker, so fee 0 + spread + slippage + impact + gas)
        assert signal.expected_cost_bps >= 0
        assert signal.ev_after_costs_bps == signal.expected_edge_bps - signal.expected_cost_bps
