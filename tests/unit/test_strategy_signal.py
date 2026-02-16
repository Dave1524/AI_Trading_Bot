"""Unit tests for StrategySignal contract (STRAT-002)."""

import pytest

from contracts import StrategySignal, InvalidationRules
from contracts.enums import MarketState, OrderIntent


class TestStrategySignalContract:
    """StrategySignal: required fields, types, ranges, ev_after_costs_bps, Redis round-trip."""

    def test_required_fields_present(self):
        s = StrategySignal(
            market_state=MarketState.RANGE,
            setup_id="wyckoff_spring",
            direction="YES",
            probability=0.62,
            confidence=0.70,
            expected_edge_bps=120.0,
            expected_cost_bps=30.0,
            ev_after_costs_bps=90.0,
            expected_fill_prob=0.85,
            time_horizon_sec=300,
            invalidations=InvalidationRules(),
            order_intent=OrderIntent.MAKER_LIMIT,
            tags=["wyckoff_spring"],
        )
        assert s.market_state == MarketState.RANGE
        assert s.setup_id == "wyckoff_spring"
        assert s.direction == "YES"
        assert s.probability == 0.62
        assert s.confidence == 0.70
        assert s.expected_edge_bps == 120.0
        assert s.expected_cost_bps == 30.0
        assert s.ev_after_costs_bps == 90.0
        assert s.expected_fill_prob == 0.85
        assert s.time_horizon_sec == 300
        assert s.order_intent == OrderIntent.MAKER_LIMIT
        assert "wyckoff_spring" in s.tags

    def test_direction_yes_no(self):
        for direction in ("YES", "NO"):
            s = StrategySignal(
                market_state=MarketState.RANGE,
                setup_id="ta_baseline",
                direction=direction,
                probability=0.5,
                confidence=0.6,
                expected_edge_bps=0.0,
                expected_cost_bps=0.0,
                ev_after_costs_bps=0.0,
                expected_fill_prob=0.5,
                time_horizon_sec=300,
                invalidations=InvalidationRules(),
                order_intent=OrderIntent.MAKER_LIMIT,
                tags=[],
            )
            assert s.direction in ("YES", "NO")

    def test_ev_after_costs_bps_equals_edge_minus_cost(self):
        expected_edge_bps = 200.0
        expected_cost_bps = 50.0
        s = StrategySignal(
            market_state=MarketState.RANGE,
            setup_id="upthrust",
            direction="NO",
            probability=0.55,
            confidence=0.65,
            expected_edge_bps=expected_edge_bps,
            expected_cost_bps=expected_cost_bps,
            ev_after_costs_bps=expected_edge_bps - expected_cost_bps,
            expected_fill_prob=0.8,
            time_horizon_sec=300,
            invalidations=InvalidationRules(),
            order_intent=OrderIntent.MAKER_LIMIT,
            tags=["upthrust"],
        )
        assert s.ev_after_costs_bps == expected_edge_bps - expected_cost_bps

    def test_ev_round_trip_assertion(self):
        """Phase 4 gate: ev_after_costs_bps = expected_edge_bps - expected_cost_bps."""
        edge = 150.0
        cost = 40.0
        s = StrategySignal(
            market_state=MarketState.TREND_UP,
            setup_id="bos_retest",
            direction="YES",
            probability=0.58,
            confidence=0.60,
            expected_edge_bps=edge,
            expected_cost_bps=cost,
            ev_after_costs_bps=edge - cost,
            expected_fill_prob=0.9,
            time_horizon_sec=300,
            invalidations=InvalidationRules(time_expiry_sec=300, time_in_trade_exit_sec=120),
            order_intent=OrderIntent.MAKER_LIMIT,
            tags=["bos_retest"],
        )
        assert s.ev_after_costs_bps == s.expected_edge_bps - s.expected_cost_bps

    def test_to_redis_hash_from_redis_hash_round_trip(self):
        inv = InvalidationRules(
            price_below=0.45,
            price_above=None,
            time_expiry_sec=300,
            time_in_trade_exit_sec=120,
            volatility_exceeds_atr_mult=None,
        )
        s = StrategySignal(
            market_state=MarketState.RANGE,
            setup_id="wyckoff_spring",
            direction="YES",
            probability=0.65,
            confidence=0.72,
            expected_edge_bps=100.0,
            expected_cost_bps=25.0,
            ev_after_costs_bps=75.0,
            expected_fill_prob=0.88,
            time_horizon_sec=300,
            invalidations=inv,
            order_intent=OrderIntent.MAKER_LIMIT,
            tags=["wyckoff_spring", "pa"],
        )
        h = s.to_redis_hash()
        back = StrategySignal.from_redis_hash(h)
        assert back.market_state == s.market_state
        assert back.setup_id == s.setup_id
        assert back.direction == s.direction
        assert back.probability == s.probability
        assert back.confidence == s.confidence
        assert back.expected_edge_bps == s.expected_edge_bps
        assert back.expected_cost_bps == s.expected_cost_bps
        assert back.ev_after_costs_bps == s.ev_after_costs_bps
        assert back.expected_fill_prob == s.expected_fill_prob
        assert back.time_horizon_sec == s.time_horizon_sec
        assert back.order_intent == s.order_intent
        assert back.tags == s.tags
        assert back.invalidations.price_below == inv.price_below
        assert back.invalidations.time_expiry_sec == inv.time_expiry_sec
        assert back.invalidations.time_in_trade_exit_sec == inv.time_in_trade_exit_sec
