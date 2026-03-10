"""SPEC-002: Build StrategySignal from TA components (indicators, cost, contrarian)."""

from __future__ import annotations

from typing import Any

from contracts import CostModelOutput, InvalidationRules, StrategySignal
from contracts.enums import MarketState, OrderIntent


def _probability_to_direction(probability: float) -> str:
    return "YES" if probability >= 0.5 else "NO"


def _edge_bps(probability: float, market_odds: float) -> float:
    """Expected edge in bps: (prob - market_odds) * 10000 (Polymarket price in [0,1])."""
    return (probability - market_odds) * 10_000.0


def build_ta_signal(
    market_id: str,
    indicators: dict[str, Any],
    market_odds: float,
    probability: float,
    confidence: float,
    cost_output: CostModelOutput | None,
    fill_prob: float,
    config: Any,
    tags_extra: list[str] | None = None,
) -> StrategySignal:
    """Build StrategySignal with all contract fields.

    - direction: YES/NO from probability.
    - expected_edge_bps: from probability vs market_odds.
    - expected_cost_bps: from cost model (0 if None).
    - ev_after_costs_bps: expected_edge_bps - expected_cost_bps.
    - expected_fill_prob: from liquidity checker.
    - time_horizon_sec, order_intent, invalidations: from config/defaults.
    - tags: indicator tags (rsi, ema, volume) + tags_extra (e.g. contrarian_divergence).
    """
    direction = _probability_to_direction(probability)
    expected_cost_bps = cost_output.expected_cost_bps if cost_output else 0.0
    expected_edge_bps = _edge_bps(probability, market_odds)
    ev_after_costs_bps = expected_edge_bps - expected_cost_bps

    time_horizon_sec = getattr(config, "default_time_horizon_sec", 300)
    order_intent_str = getattr(config, "default_order_intent", "MAKER_LIMIT")
    try:
        order_intent = OrderIntent(order_intent_str)
    except ValueError:
        order_intent = OrderIntent.MAKER_LIMIT

    # Baseline invalidations: time-in-trade exit + adverse price move (PR C)
    # Mirrors playbook defaults: 120s time stop, 2 cents adverse-move invalidation
    baseline_time_in_trade_sec = getattr(
        config, "default_baseline_time_in_trade_exit_sec", 120
    )
    invalidation_offset = getattr(
        config, "default_baseline_invalidation_offset", 0.02
    )  # odds-space offset (e.g. 0.015 = 1.5 cents)
    if direction == "YES":
        price_below = max(0.0, market_odds - invalidation_offset)
        invalidations = InvalidationRules(
            price_below=price_below,
            price_above=None,
            time_in_trade_exit_sec=baseline_time_in_trade_sec,
        )
    else:
        price_above = min(1.0, market_odds + invalidation_offset)
        invalidations = InvalidationRules(
            price_below=None,
            price_above=price_above,
            time_in_trade_exit_sec=baseline_time_in_trade_sec,
        )

    tags = list(indicators.get("_tags", []))
    if tags_extra:
        tags.extend(tags_extra)
    if "ta_baseline" not in tags:
        tags.insert(0, "ta_baseline")

    # Simple market state from EMA if available; otherwise RANGE
    market_state = MarketState.RANGE
    if "ema_fast" in indicators and "ema_slow" in indicators:
        fast = indicators["ema_fast"]
        slow = indicators["ema_slow"]
        if fast > slow * 1.001:
            market_state = MarketState.TREND_UP
        elif fast < slow * 0.999:
            market_state = MarketState.TREND_DOWN

    return StrategySignal(
        market_state=market_state,
        setup_id="ta_baseline",
        direction=direction,
        probability=max(0.0, min(1.0, probability)),
        confidence=max(0.0, min(1.0, confidence)),
        expected_edge_bps=expected_edge_bps,
        expected_cost_bps=expected_cost_bps,
        ev_after_costs_bps=ev_after_costs_bps,
        expected_fill_prob=max(0.0, min(1.0, fill_prob)),
        time_horizon_sec=time_horizon_sec,
        invalidations=invalidations,
        order_intent=order_intent,
        tags=tags,
    )
