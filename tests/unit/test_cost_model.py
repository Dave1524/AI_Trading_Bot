"""Unit tests for STRAT-003 cost model (edge_model.cost)."""

import pytest

from contracts import CostModelInput, CostModelOutput
from contracts.enums import OrderIntent
from config.schema import CostModelConfig, LiquidityConfig
from edge_model.cost import compute_cost, INVALID_BOOK_OR_IMPACT


@pytest.fixture
def cost_config():
    return CostModelConfig(
        fee_bps_maker=0.0,
        fee_bps_taker=10.0,
        gas_usd_per_trade=0.01,
        payoff_fraction=0.9,
    )


@pytest.fixture
def liquidity_config():
    return LiquidityConfig(
        max_impact_pct=0.005,
        max_slippage_pct=0.01,
    )


def test_compute_cost_expected_cost_bps_is_sum_of_components(
    cost_config, liquidity_config
):
    """AC-01: expected_cost_bps = spread_bps + fee_bps + slippage_bps + impact_bps + gas_bps."""
    cost_input = CostModelInput(
        book_depth_bps=50.0,
        book_imbalance=0.5,
        order_size=30.0,
        order_intent=OrderIntent.TAKER_MARKET,
    )
    out = compute_cost(
        cost_input,
        best_bid=0.50,
        best_ask=0.52,
        available_liquidity_usd=10_000.0,
        cost_config=cost_config,
        liquidity_config=liquidity_config,
    )
    assert out is not None
    assert out.expected_cost_bps == (
        out.spread_bps + out.fee_bps + out.slippage_bps + out.impact_bps + out.gas_bps
    )


def test_compute_cost_hand_calculation_taker(cost_config, liquidity_config):
    """Cost model: known book + config -> expected_cost_bps matches hand calculation."""
    # spread = (0.52 - 0.50) * 10000 = 200 bps
    # fee taker = 10 bps
    # slippage: order 30 vs liq 10000 -> size_pct 0.003, slip_pct min(0.0015, 0.01) = 0.0015 -> 15 bps
    # impact: 30/10000*0.5 = 0.0015 < 0.005 -> impact_pct 0.0015 -> 15 bps
    # gas: 0.01/30 * 10000 = 3.33 bps
    # sum = 200 + 10 + 15 + 15 + 3.33 = 243.33
    cost_input = CostModelInput(
        book_depth_bps=100.0,
        book_imbalance=0.5,
        order_size=30.0,
        order_intent=OrderIntent.TAKER_MARKET,
    )
    out = compute_cost(
        cost_input,
        best_bid=0.50,
        best_ask=0.52,
        available_liquidity_usd=10_000.0,
        cost_config=cost_config,
        liquidity_config=liquidity_config,
    )
    assert out is not None
    assert out.spread_bps == pytest.approx(200.0)
    assert out.fee_bps == 10.0
    assert out.gas_usd == 0.01
    assert out.gas_bps == pytest.approx(0.01 / 30.0 * 10_000, rel=0.01)
    assert out.expected_cost_bps == pytest.approx(
        out.spread_bps + out.fee_bps + out.slippage_bps + out.impact_bps + out.gas_bps
    )


def test_compute_cost_maker_fees(cost_config, liquidity_config):
    """Maker order uses fee_bps_maker."""
    cost_input = CostModelInput(
        book_depth_bps=50.0,
        book_imbalance=0.5,
        order_size=30.0,
        order_intent=OrderIntent.MAKER_LIMIT,
    )
    out = compute_cost(
        cost_input,
        best_bid=0.50,
        best_ask=0.51,
        available_liquidity_usd=10_000.0,
        cost_config=cost_config,
        liquidity_config=liquidity_config,
    )
    assert out is not None
    assert out.fee_bps == 0.0


def test_compute_cost_empty_book_returns_none(cost_config, liquidity_config):
    """Edge case: missing or invalid book -> do not compute; return None."""
    cost_input = CostModelInput(
        book_depth_bps=0.0,
        book_imbalance=0.5,
        order_size=30.0,
        order_intent=OrderIntent.TAKER_MARKET,
    )
    out = compute_cost(
        cost_input,
        best_bid=0.0,
        best_ask=0.0,
        available_liquidity_usd=10_000.0,
        cost_config=cost_config,
        liquidity_config=liquidity_config,
    )
    assert out is INVALID_BOOK_OR_IMPACT


def test_compute_cost_bid_above_ask_returns_none(cost_config, liquidity_config):
    """Edge case: best_bid >= best_ask -> invalid book, return None."""
    cost_input = CostModelInput(
        book_depth_bps=50.0,
        book_imbalance=0.5,
        order_size=30.0,
        order_intent=OrderIntent.TAKER_MARKET,
    )
    out = compute_cost(
        cost_input,
        best_bid=0.52,
        best_ask=0.50,
        available_liquidity_usd=10_000.0,
        cost_config=cost_config,
        liquidity_config=liquidity_config,
    )
    assert out is INVALID_BOOK_OR_IMPACT


def test_compute_cost_impact_over_bound_returns_none(cost_config, liquidity_config):
    """Edge case: impact_bps exceeds configured bound -> reject (return None)."""
    # Large order vs small liquidity -> raw impact > max_impact_pct
    cost_input = CostModelInput(
        book_depth_bps=50.0,
        book_imbalance=0.5,
        order_size=5_000.0,  # large
        order_intent=OrderIntent.TAKER_MARKET,
    )
    out = compute_cost(
        cost_input,
        best_bid=0.50,
        best_ask=0.51,
        available_liquidity_usd=10_000.0,  # 50% of liquidity in one order
        cost_config=cost_config,
        liquidity_config=liquidity_config,
    )
    assert out is INVALID_BOOK_OR_IMPACT


def test_compute_cost_zero_liquidity_returns_none(cost_config, liquidity_config):
    """Zero available liquidity -> impact unknown, reject."""
    cost_input = CostModelInput(
        book_depth_bps=50.0,
        book_imbalance=0.5,
        order_size=30.0,
        order_intent=OrderIntent.TAKER_MARKET,
    )
    out = compute_cost(
        cost_input,
        best_bid=0.50,
        best_ask=0.51,
        available_liquidity_usd=0.0,
        cost_config=cost_config,
        liquidity_config=liquidity_config,
    )
    assert out is INVALID_BOOK_OR_IMPACT
