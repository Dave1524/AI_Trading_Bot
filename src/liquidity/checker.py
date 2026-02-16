"""STRAT-004: Liquidity eligibility checker.

Checks:
- FR-01: min liquidity >$5k within 2% of mid
- FR-02: position cap at 1% of available liquidity
- FR-05: impact rejection when >0.5%
- FR-06: per-market config overrides (thinner markets get stricter rules)
- FR-07: available_liquidity = depth within 2% of mid (from LiquiditySnapshot)
"""

import logging
from typing import Any

from contracts import LiquiditySnapshot, LiquidityCheckResult

logger = logging.getLogger(__name__)


def _get_effective_config(
    global_config: Any,
    market_overrides: dict[str, dict] | None = None,
    market_id: str | None = None,
) -> dict:
    """Resolve effective liquidity config for a market.

    Precedence: per-market override > global config > defaults.
    """
    defaults = {
        "min_liquidity_usd": 5000.0,
        "max_position_pct_of_liquidity": 0.01,
        "max_impact_pct": 0.005,
    }
    # Pull from global config
    for key in defaults:
        val = getattr(global_config, key, None)
        if val is not None:
            defaults[key] = val

    # Apply per-market overrides (FR-06)
    if market_overrides and market_id and market_id in market_overrides:
        overrides = market_overrides[market_id]
        for key in defaults:
            if key in overrides:
                defaults[key] = overrides[key]

    return defaults


def estimate_impact_pct(order_size_usd: float, available_liquidity_usd: float) -> float:
    """Conservative impact estimate: order_size / (2 * available_liquidity).

    Returns impact as a fraction (e.g. 0.005 = 0.5%).
    If no liquidity, returns 1.0 (100% impact = always rejected).
    """
    if available_liquidity_usd <= 0:
        return 1.0
    return order_size_usd / (2.0 * available_liquidity_usd)


def cap_position_size(
    requested_size_usd: float,
    available_liquidity_usd: float,
    max_position_pct: float = 0.01,
) -> float:
    """Cap position size at max_position_pct of available liquidity (FR-02).

    Returns the smaller of requested_size and the cap.
    """
    cap = available_liquidity_usd * max_position_pct
    return min(requested_size_usd, cap)


def check_eligibility(
    snapshot: LiquiditySnapshot,
    order_size_usd: float,
    liquidity_config: Any,
    market_overrides: dict[str, dict] | None = None,
    market_id: str | None = None,
) -> LiquidityCheckResult:
    """Full liquidity eligibility check for a proposed trade.

    Checks in order:
    1. Mid price / book available (edge case §6.6)
    2. Min liquidity (FR-01)
    3. Position cap (FR-02) — caps size if too large
    4. Impact rejection (FR-05)

    Returns LiquidityCheckResult with allowed, reason, and capped_size.
    """
    eff = _get_effective_config(liquidity_config, market_overrides, market_id)
    min_liq = eff["min_liquidity_usd"]
    max_pos_pct = eff["max_position_pct_of_liquidity"]
    max_impact = eff["max_impact_pct"]

    # Edge case: mid price or book unavailable (§6.6)
    if snapshot.mid_price <= 0 or snapshot.available_liquidity_usd <= 0:
        return LiquidityCheckResult(
            allowed=False,
            reason="mid price or book unavailable",
        )

    # FR-01: min liquidity check
    if snapshot.available_liquidity_usd < min_liq:
        return LiquidityCheckResult(
            allowed=False,
            reason=f"insufficient liquidity: ${snapshot.available_liquidity_usd:.0f} < ${min_liq:.0f}",
        )

    # FR-02: position cap
    capped = cap_position_size(order_size_usd, snapshot.available_liquidity_usd, max_pos_pct)

    # FR-05: impact check on capped size
    impact = estimate_impact_pct(capped, snapshot.available_liquidity_usd)
    if impact > max_impact:
        return LiquidityCheckResult(
            allowed=False,
            reason=f"impact {impact:.4f} > max {max_impact:.4f}",
        )

    # All checks passed
    if capped < order_size_usd:
        logger.info(
            "Position capped: requested $%.2f -> $%.2f (%.1f%% of $%.0f liquidity)",
            order_size_usd, capped, max_pos_pct * 100, snapshot.available_liquidity_usd,
        )

    return LiquidityCheckResult(
        allowed=True,
        reason="",
        capped_size=capped,
    )
