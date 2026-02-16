"""STRAT-003: Runtime cost model — spread, fees, slippage, impact, gas → expected_cost_bps."""

import logging
from typing import Any

from contracts import CostModelInput, CostModelOutput
from contracts.enums import OrderIntent

logger = logging.getLogger(__name__)

# Sentinel: return None when book invalid or impact over bound (caller rejects trade)
INVALID_BOOK_OR_IMPACT = None


def _fee_bps(order_intent: OrderIntent, fee_bps_maker: float, fee_bps_taker: float) -> float:
    if order_intent == OrderIntent.MAKER_LIMIT:
        return fee_bps_maker
    return fee_bps_taker


def _spread_bps(best_bid: float, best_ask: float) -> float:
    """Spread in bps of price (Polymarket prices in [0, 1])."""
    return (best_ask - best_bid) * 10_000


def _slippage_bps(
    order_size_usd: float,
    available_liquidity_usd: float,
    book_depth_bps: float,
    max_slippage_pct: float,
) -> float:
    """Estimate slippage from order size vs depth. If depth_bps is 0, use size vs liquidity."""
    if available_liquidity_usd <= 0:
        return max_slippage_pct * 100  # conservative: full max
    size_pct = order_size_usd / available_liquidity_usd
    if book_depth_bps > 0:
        # Rough: slippage scales with size/depth
        slip_pct = min(size_pct * 0.5, max_slippage_pct)
    else:
        slip_pct = min(size_pct * 0.5, max_slippage_pct)
    return slip_pct * 10_000


def _impact_bps(
    order_size_usd: float,
    available_liquidity_usd: float,
    max_impact_pct: float,
) -> tuple[float, bool]:
    """Conservative impact estimate from order size vs liquidity.
    Returns (impact_bps, within_bound). If not within_bound, caller should reject."""
    if available_liquidity_usd <= 0:
        return (max_impact_pct * 10_000, False)  # unknown liquidity -> treat as over bound
    raw_impact_pct = (order_size_usd / available_liquidity_usd) * 0.5
    impact_bps = min(raw_impact_pct, max_impact_pct) * 10_000
    within_bound = raw_impact_pct <= max_impact_pct
    return (impact_bps, within_bound)


def _gas_bps(gas_usd: float, position_size_usd: float) -> float:
    """Convert gas USD to bps of position size."""
    if position_size_usd <= 0:
        return 0.0
    return (gas_usd / position_size_usd) * 10_000


def compute_cost(
    cost_input: CostModelInput,
    best_bid: float,
    best_ask: float,
    available_liquidity_usd: float,
    cost_config: Any,
    liquidity_config: Any,
) -> CostModelOutput | None:
    """Compute CostModelOutput for a market/order. Returns None if book invalid or impact over bound.

    - Empty/invalid book (best_bid >= best_ask or missing): return None.
    - impact_bps > configured max: return None (caller rejects trade).
    """
    if best_bid <= 0 and best_ask <= 0:
        logger.debug("Cost model: missing best_bid/best_ask, skipping")
        return INVALID_BOOK_OR_IMPACT
    if best_bid >= best_ask:
        logger.debug("Cost model: invalid book (best_bid >= best_ask), skipping")
        return INVALID_BOOK_OR_IMPACT

    spread_bps = _spread_bps(best_bid, best_ask)
    fee_bps = _fee_bps(
        cost_input.order_intent,
        getattr(cost_config, "fee_bps_maker", 0.0),
        getattr(cost_config, "fee_bps_taker", 10.0),
    )
    slippage_bps = _slippage_bps(
        cost_input.order_size,
        available_liquidity_usd,
        cost_input.book_depth_bps,
        getattr(liquidity_config, "max_slippage_pct", 0.01),
    )
    impact_bps, impact_within_bound = _impact_bps(
        cost_input.order_size,
        available_liquidity_usd,
        getattr(liquidity_config, "max_impact_pct", 0.005),
    )
    if not impact_within_bound:
        logger.debug(
            "Cost model: estimated impact exceeds bound (impact_bps %.1f), rejecting",
            impact_bps,
        )
        return INVALID_BOOK_OR_IMPACT

    gas_usd = getattr(cost_config, "gas_usd_per_trade", 0.01)
    gas_bps = _gas_bps(gas_usd, cost_input.order_size)

    expected_cost_bps = spread_bps + fee_bps + slippage_bps + impact_bps + gas_bps

    return CostModelOutput(
        spread_bps=spread_bps,
        fee_bps=fee_bps,
        slippage_bps=slippage_bps,
        impact_bps=impact_bps,
        gas_usd=gas_usd,
        gas_bps=gas_bps,
        expected_cost_bps=expected_cost_bps,
    )
