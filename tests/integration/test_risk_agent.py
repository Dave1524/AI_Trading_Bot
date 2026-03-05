"""Integration tests for Risk Manager agent (SPEC-003): Redis read/write, veto, latency."""

import json
import time

import pytest

from agents import RiskManagerAgent
from config.loader import load_config
from contracts import InvalidationRules, RiskPortfolioState, StrategySignal, TradeLog
from contracts.enums import MarketState, OrderIntent, TradeOutcome
from redis_layer.keys import (
    market_liquidity,
    risk_portfolio,
    signal_ta,
    system_data_stale,
    trade_log,
)


class TestRiskRedisReadWrite:
    """Risk reads TA signals, liquidity, trade logs; writes risk:portfolio."""

    def test_risk_reads_redis_writes_portfolio(
        self, redis_client, redis_ops, default_config
    ):
        """Risk reads TA signal + liquidity, writes risk:portfolio."""
        redis_ops.string_set(system_data_stale(), "0")
        market_id = "risk_market_1"
        default_config.data_pipeline.market_ids = [market_id]

        # Seed TA signal
        sig = StrategySignal(
            market_state=MarketState.RANGE,
            setup_id="ta_baseline",
            direction="YES",
            probability=0.62,
            confidence=0.7,
            expected_edge_bps=120.0,
            expected_cost_bps=50.0,
            ev_after_costs_bps=70.0,
            expected_fill_prob=0.9,
            time_horizon_sec=300,
            invalidations=InvalidationRules(),
            order_intent=OrderIntent.MAKER_LIMIT,
            tags=["ta_baseline"],
        )
        redis_ops.hash_set(signal_ta(market_id), sig.to_redis_hash())

        # Seed liquidity
        redis_ops.string_set(
            market_liquidity(market_id),
            json.dumps({
                "mid_price": 0.5,
                "available_liquidity_usd": 50000.0,
                "depth_bps": 40.0,
                "imbalance": 0.55,
            }),
        )

        agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.redis_ops = redis_ops
        agent.run_cycle()

        data = redis_ops.hash_get(risk_portfolio())
        assert data, "Risk should write risk:portfolio"
        state = RiskPortfolioState.from_redis_hash(data)
        assert state.status in ("approved", "veto")
        assert "reason" in data
        assert "timestamp" in data

    def test_risk_veto_on_daily_loss(
        self, redis_client, redis_ops, default_config
    ):
        """Risk vetoes when daily loss exceeds cap (live mode only)."""
        default_config.executor.paper_mode = False  # loss blocks only apply in live mode
        redis_ops.string_set(system_data_stale(), "0")
        market_id = "veto_market"
        default_config.data_pipeline.market_ids = [market_id]

        # Seed TA signal
        sig = StrategySignal(
            market_state=MarketState.RANGE,
            setup_id="ta_baseline",
            direction="YES",
            probability=0.6,
            confidence=0.7,
            expected_edge_bps=100.0,
            expected_cost_bps=50.0,
            ev_after_costs_bps=50.0,
            expected_fill_prob=0.9,
            time_horizon_sec=300,
            invalidations=InvalidationRules(),
            order_intent=OrderIntent.MAKER_LIMIT,
            tags=["ta_baseline"],
        )
        redis_ops.hash_set(signal_ta(market_id), sig.to_redis_hash())
        redis_ops.string_set(
            market_liquidity(market_id),
            json.dumps({
                "mid_price": 0.5,
                "available_liquidity_usd": 50000.0,
                "depth_bps": 40.0,
                "imbalance": 0.5,
            }),
        )

        # Seed trade logs: 3% daily loss (triggers veto)
        now_ts = time.time()
        tl = TradeLog(
            market_id=market_id,
            direction="YES",
            size=100.0,
            outcome=TradeOutcome.LOSS,
            pnl_pct=-0.03,
            timestamp_placed=now_ts - 3600,
            expected_cost_bps=50.0,
            realized_cost_bps=50.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True,
            timestamp_fill=now_ts - 3600,
        )
        redis_ops.hash_set(trade_log("t001"), tl.to_redis_hash())

        agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.redis_ops = redis_ops
        agent.run_cycle()

        data = redis_ops.hash_get(risk_portfolio())
        assert data
        state = RiskPortfolioState.from_redis_hash(data)
        assert state.status == "veto"
        assert state.reason == "daily_cap"

    def test_risk_latency_budget(self, redis_client, redis_ops, default_config):
        """Risk completes cycle within 50ms (NFR-01)."""
        redis_ops.string_set(system_data_stale(), "0")
        market_id = "latency_market"
        default_config.data_pipeline.market_ids = [market_id]
        sig = StrategySignal(
            market_state=MarketState.RANGE,
            setup_id="ta_baseline",
            direction="YES",
            probability=0.6,
            confidence=0.7,
            expected_edge_bps=100.0,
            expected_cost_bps=50.0,
            ev_after_costs_bps=50.0,
            expected_fill_prob=0.9,
            time_horizon_sec=300,
            invalidations=InvalidationRules(),
            order_intent=OrderIntent.MAKER_LIMIT,
            tags=["ta_baseline"],
        )
        redis_ops.hash_set(signal_ta(market_id), sig.to_redis_hash())
        redis_ops.string_set(
            market_liquidity(market_id),
            json.dumps({
                "mid_price": 0.5,
                "available_liquidity_usd": 50000.0,
                "depth_bps": 40.0,
                "imbalance": 0.5,
            }),
        )

        agent = RiskManagerAgent(config=default_config, redis_client=redis_client)
        agent._initialize()
        agent.redis_ops = redis_ops

        t0 = time.perf_counter()
        agent.run_cycle()
        elapsed_ms = (time.perf_counter() - t0) * 1000

        # Allow 100ms in CI; NFR-01 target is 50ms
        assert elapsed_ms < 100, f"Risk cycle took {elapsed_ms:.1f}ms (target <50ms)"
