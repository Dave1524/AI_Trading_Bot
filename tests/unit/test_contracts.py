"""Unit tests for shared contracts — serialization round-trip and validation."""

import pytest
from contracts import (
    MarketState, OrderIntent, TradeOutcome, AgentStatus,
    CostModelInput, CostModelOutput,
    LiquiditySnapshot, LiquidityConfig,
    StrategySignal, InvalidationRules,
    TradeLog, RiskPortfolioState,
)


class TestEnums:
    def test_market_state_values(self):
        assert MarketState.RANGE.value == "RANGE"
        assert MarketState.TREND_UP.value == "TREND_UP"
        assert len(MarketState) == 5

    def test_order_intent_values(self):
        assert OrderIntent.MAKER_LIMIT.value == "MAKER_LIMIT"
        assert OrderIntent.TAKER_MARKET.value == "TAKER_MARKET"
        assert OrderIntent.TAKER_LIMIT.value == "TAKER_LIMIT"

    def test_trade_outcome_values(self):
        assert TradeOutcome.WIN.value == "win"
        assert TradeOutcome.LOSS.value == "loss"
        assert TradeOutcome.ABSTAIN.value == "abstain"

    def test_agent_status_values(self):
        assert AgentStatus.INIT.value == "INIT"
        assert AgentStatus.RUNNING.value == "RUNNING"
        assert AgentStatus.HALTED.value == "HALTED"
        assert len(AgentStatus) == 6

    def test_enum_string_comparison(self):
        assert MarketState.RANGE == "RANGE"
        assert OrderIntent.MAKER_LIMIT == "MAKER_LIMIT"


class TestCostModel:
    def test_input_round_trip(self, sample_cost_model_input):
        d = sample_cost_model_input.to_dict()
        restored = CostModelInput.from_dict(d)
        assert restored == sample_cost_model_input
        assert d["order_intent"] == "TAKER_MARKET"

    def test_output_round_trip(self, sample_cost_model_output):
        d = sample_cost_model_output.to_dict()
        restored = CostModelOutput.from_dict(d)
        assert restored == sample_cost_model_output

    def test_output_from_string_dict(self):
        d = {"spread_bps": "10", "fee_bps": "5", "slippage_bps": "8",
             "impact_bps": "3", "gas_usd": "0.5", "gas_bps": "2",
             "expected_cost_bps": "28"}
        output = CostModelOutput.from_dict(d)
        assert output.spread_bps == 10.0
        assert output.expected_cost_bps == 28.0


class TestLiquidity:
    def test_snapshot_round_trip(self, sample_liquidity_snapshot):
        d = sample_liquidity_snapshot.to_dict()
        restored = LiquiditySnapshot.from_dict(d)
        assert restored.mid_price == sample_liquidity_snapshot.mid_price
        assert restored.available_liquidity_usd == sample_liquidity_snapshot.available_liquidity_usd
        assert "depth_l2_breakdown" not in d  # None fields omitted

    def test_snapshot_with_l2(self):
        snap = LiquiditySnapshot(
            mid_price=0.5, available_liquidity_usd=10000.0,
            depth_bps=30.0, imbalance=0.5,
            depth_l2_breakdown={"bid": [100, 200], "ask": [150, 250]},
        )
        d = snap.to_dict()
        assert "depth_l2_breakdown" in d

    def test_config_defaults(self):
        config = LiquidityConfig()
        assert config.min_liquidity_usd == 5000.0
        assert config.max_position_pct_of_liquidity == 0.01


class TestStrategySignal:
    def test_redis_hash_round_trip(self, sample_strategy_signal):
        h = sample_strategy_signal.to_redis_hash()
        # All values should be strings (Redis hash)
        for v in h.values():
            assert isinstance(v, str)

        restored = StrategySignal.from_redis_hash(h)
        assert restored.market_state == sample_strategy_signal.market_state
        assert restored.setup_id == sample_strategy_signal.setup_id
        assert restored.direction == sample_strategy_signal.direction
        assert restored.probability == sample_strategy_signal.probability
        assert restored.confidence == sample_strategy_signal.confidence
        assert restored.ev_after_costs_bps == sample_strategy_signal.ev_after_costs_bps
        assert restored.order_intent == sample_strategy_signal.order_intent
        assert restored.tags == sample_strategy_signal.tags
        assert restored.invalidations.price_below == 0.45
        assert restored.invalidations.price_above == 0.75
        assert restored.invalidations.time_expiry_sec == 600

    def test_invalidation_none_fields(self):
        inv = InvalidationRules()
        d = inv.to_dict()
        assert d["price_below"] == ""
        assert d["volatility_exceeds_atr_mult"] == ""
        restored = InvalidationRules.from_dict(d)
        assert restored.price_below is None
        assert restored.volatility_exceeds_atr_mult is None

    def test_empty_tags(self):
        sig = StrategySignal(
            market_state=MarketState.TREND_UP, setup_id="bos_retest",
            direction="NO", probability=0.6, confidence=0.5,
            expected_edge_bps=100, expected_cost_bps=40, ev_after_costs_bps=60,
            expected_fill_prob=0.9, time_horizon_sec=600,
            invalidations=InvalidationRules(), order_intent=OrderIntent.TAKER_LIMIT,
            tags=[],
        )
        h = sig.to_redis_hash()
        restored = StrategySignal.from_redis_hash(h)
        assert restored.tags == []


class TestTradeLog:
    def test_redis_hash_round_trip(self, sample_trade_log):
        h = sample_trade_log.to_redis_hash()
        for v in h.values():
            assert isinstance(v, str)

        restored = TradeLog.from_redis_hash(h)
        assert restored.market_id == sample_trade_log.market_id
        assert restored.outcome == TradeOutcome.WIN
        assert restored.filled is True
        assert restored.timestamp_fill == 1700000005.0
        assert restored.order_intent == OrderIntent.MAKER_LIMIT

    def test_no_fill_timestamp(self):
        log = TradeLog(
            market_id="m1", direction="NO", size=5.0,
            outcome=TradeOutcome.LOSS, pnl_pct=-0.01,
            timestamp_placed=1700000000.0,
            expected_cost_bps=30.0, realized_cost_bps=35.0,
            order_intent=OrderIntent.TAKER_MARKET,
            filled=False, timestamp_fill=None,
        )
        h = log.to_redis_hash()
        assert h["timestamp_fill"] == ""
        restored = TradeLog.from_redis_hash(h)
        assert restored.timestamp_fill is None
        assert restored.filled is False

    def test_market_slug_serialization(self):
        """PR D: market_slug round-trips; missing slug falls back to None."""
        log = TradeLog(
            market_id="cond_xyz", direction="YES", size=1.0,
            outcome=TradeOutcome.WIN, pnl_pct=0.01,
            timestamp_placed=1700000000.0,
            expected_cost_bps=10.0, realized_cost_bps=10.0,
            order_intent=OrderIntent.MAKER_LIMIT,
            filled=True, timestamp_fill=1700000005.0,
            market_slug="btc-updown-5m",
        )
        h = log.to_redis_hash()
        assert "market_slug" in h
        assert h["market_slug"] == "btc-updown-5m"
        restored = TradeLog.from_redis_hash(h)
        assert restored.market_slug == "btc-updown-5m"

    def test_market_slug_optional_backward_compat(self):
        """Old entries without market_slug deserialize with market_slug=None."""
        h = {
            "market_id": "cond_old",
            "direction": "NO",
            "size": "1.0",
            "outcome": "loss",
            "pnl_pct": "-0.01",
            "timestamp_placed": "1700000000.0",
            "expected_cost_bps": "10.0",
            "realized_cost_bps": "10.0",
            "order_intent": "TAKER_MARKET",
            "filled": "1",
            "timestamp_fill": "",
            "setup_id": "unknown",
            "exit_reason_code": "filled_sl",
            "gas_usd": "0.0",
            "llm_usd": "0.0",
        }
        restored = TradeLog.from_redis_hash(h)
        assert restored.market_slug is None
        assert restored.market_id == "cond_old"


class TestRiskPortfolioState:
    def test_redis_hash_round_trip(self):
        state = RiskPortfolioState(
            status="approved",
            max_size_pct=0.003,
            reason="ok",
            timestamp=1700000000.0,
        )
        h = state.to_redis_hash()
        restored = RiskPortfolioState.from_redis_hash(h)
        assert restored.status == state.status
        assert restored.max_size_pct == state.max_size_pct
        assert restored.reason == state.reason
        assert restored.timestamp == state.timestamp

    def test_veto_round_trip(self):
        state = RiskPortfolioState(
            status="veto",
            max_size_pct=0.0,
            reason="daily_cap",
            timestamp=1700000000.0,
        )
        h = state.to_redis_hash()
        restored = RiskPortfolioState.from_redis_hash(h)
        assert restored.status == "veto"
        assert restored.reason == "daily_cap"
