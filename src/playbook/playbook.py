"""STRAT-002: Playbook — hypothesis results to single StrategySignal (tie-break, gating, invalidations)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from contracts import (
    CostModelOutput,
    HypothesisResult,
    InvalidationRules,
    StrategySignal,
)
from contracts.enums import MarketState, OrderIntent

from config.schema import PlaybookConfig, GlobalConfig
from .range import is_at_range_boundary, range_support_resistance
from .volume import apply_volume_confidence_modifier

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

PLAYBOOK_SETUP_IDS = frozenset({"wyckoff_spring", "upthrust", "bos_retest"})
INVALIDATION_ODDS_OFFSET = 0.02  # 2 cents in odds space for reclaim-level proxy


def _confidence_from_features(result: HypothesisResult) -> float:
    """Derive confidence from hypothesis features (reclaim_ratio, retest_ratio, etc.)."""
    f = result.features
    if "reclaim_ratio" in f:
        return max(0.0, min(1.0, 0.5 + f["reclaim_ratio"] * 0.4))
    if "retest_ratio" in f:
        return max(0.0, min(1.0, 0.5 + f["retest_ratio"] * 0.4))
    return 0.6


def _probability_from_ta_or_odds(ta_probability: float | None, market_odds: float) -> float:
    """Use TA probability when provided else market_odds or 0.55 default."""
    if ta_probability is not None:
        return max(0.0, min(1.0, ta_probability))
    return max(0.0, min(1.0, market_odds if 0 <= market_odds <= 1 else 0.55))


def _expected_edge_bps(probability: float, market_odds: float) -> float:
    return (probability - market_odds) * 10_000.0


def _build_invalidations_spring(
    market_odds: float,
    cfg: PlaybookConfig,
) -> InvalidationRules:
    price_below = max(0.0, market_odds - INVALIDATION_ODDS_OFFSET)
    return InvalidationRules(
        price_below=price_below,
        price_above=None,
        time_expiry_sec=cfg.spring_time_expiry_sec,
        time_in_trade_exit_sec=cfg.spring_time_in_trade_exit_sec,
        volatility_exceeds_atr_mult=None,
    )


def _build_invalidations_upthrust(
    market_odds: float,
    cfg: PlaybookConfig,
) -> InvalidationRules:
    price_above = min(1.0, market_odds + INVALIDATION_ODDS_OFFSET)
    return InvalidationRules(
        price_below=None,
        price_above=price_above,
        time_expiry_sec=cfg.upthrust_time_expiry_sec,
        time_in_trade_exit_sec=cfg.upthrust_time_in_trade_exit_sec,
        volatility_exceeds_atr_mult=None,
    )


def _build_invalidations_bos(cfg: PlaybookConfig) -> InvalidationRules:
    return InvalidationRules(
        price_below=None,
        price_above=None,
        time_expiry_sec=cfg.bos_time_expiry_sec,
        time_in_trade_exit_sec=cfg.bos_time_in_trade_exit_sec,
        volatility_exceeds_atr_mult=None,
    )


def _direction_for_setup(setup_id: str, result: HypothesisResult) -> str:
    if setup_id == "wyckoff_spring":
        return "YES"
    if setup_id == "upthrust":
        return "NO"
    if setup_id == "bos_retest":
        # break_direction: 1.0 = YES, 0.0 = NO
        d = result.features.get("break_direction", 0.5)
        return "YES" if d >= 0.5 else "NO"
    return "YES"


def _filter_active_playbook_results(
    results: list[HypothesisResult],
) -> list[HypothesisResult]:
    return [r for r in results if r.active and r.setup_id in PLAYBOOK_SETUP_IDS]


def _tie_break(
    candidates: list[HypothesisResult],
    priority_order: list[str],
) -> HypothesisResult | None:
    """Pick one by highest confidence, then by priority_order index."""
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    def key(r: HypothesisResult) -> tuple[float, int]:
        conf = _confidence_from_features(r)
        try:
            idx = priority_order.index(r.setup_id)
        except ValueError:
            idx = 999
        return (-conf, idx)

    return min(candidates, key=key)


def try_playbook_signal(
    market_id: str,
    market_state: MarketState | None,
    hypothesis_results: list[HypothesisResult],
    cost_output: CostModelOutput | None,
    fill_prob: float,
    market_odds: float,
    daily_trades_today: int,
    config: GlobalConfig,
    price_series: list[tuple[float, float]] | None = None,
    volume_series: list[float] | None = None,
    ta_probability: float | None = None,
    ta_confidence: float | None = None,
) -> StrategySignal | None:
    """Build one StrategySignal from playbook patterns or return None (G1, G4, no active pattern, AC-07).

    G1: market_state None -> None.
    G4: daily_trades_today >= daily_trade_cap -> None.
    Filter to wyckoff_spring, upthrust, bos_retest; gate range-based setups on at-boundary (AC-07).
    Tie-break by confidence then setup_priority_order. Apply volume confidence modifier (FR-17).
    """
    pb = config.playbook

    if market_state is None:
        return None
    if daily_trades_today >= pb.daily_trade_cap:
        return None

    candidates = _filter_active_playbook_results(hypothesis_results)
    if not candidates:
        return None

    # AC-07: range-boundary gating for Spring/Upthrust
    at_boundary = True
    if price_series and len(price_series) >= pb.range_min_bars:
        support, resistance = range_support_resistance(price_series, pb.range_min_bars)
        current_feed_price = price_series[-1][1]
        at_boundary = is_at_range_boundary(
            current_feed_price,
            support,
            resistance,
            pb.range_boundary_tolerance_pct,
        )
    filtered: list[HypothesisResult] = []
    for r in candidates:
        if r.setup_id in ("wyckoff_spring", "upthrust") and not at_boundary:
            continue
        filtered.append(r)
    if not filtered:
        return None

    chosen = _tie_break(filtered, pb.setup_priority_order)
    if chosen is None:
        return None

    # Mid-market filter: reject signals too close to 0.50 (no edge)
    if abs(market_odds - 0.5) < pb.min_entry_odds_distance:
        logger.info(
            "event=playbook_mid_market_reject market_id=%s market_odds=%.4f min_distance=%.4f",
            market_id, market_odds, pb.min_entry_odds_distance,
        )
        return None

    setup_id = chosen.setup_id
    direction = _direction_for_setup(setup_id, chosen)
    probability = _probability_from_ta_or_odds(ta_probability, market_odds)
    confidence = _confidence_from_features(chosen) if ta_confidence is None else ta_confidence
    confidence = max(0.0, min(1.0, confidence))

    confidence = apply_volume_confidence_modifier(
        confidence,
        volume_series,
        pb.volume_ma_multiplier,
        pb.volume_ma_bars,
        pb.low_volume_penalty,
        missing_volume_no_penalty=True,
    )

    expected_cost_bps = cost_output.expected_cost_bps if cost_output else 0.0
    expected_edge_bps = _expected_edge_bps(probability, market_odds)
    ev_after_costs_bps = expected_edge_bps - expected_cost_bps

    if setup_id == "wyckoff_spring":
        invalidations = _build_invalidations_spring(market_odds, pb)
    elif setup_id == "upthrust":
        invalidations = _build_invalidations_upthrust(market_odds, pb)
    else:
        invalidations = _build_invalidations_bos(pb)

    time_horizon_sec = pb.default_time_horizon_sec
    order_intent = OrderIntent.MAKER_LIMIT
    tags = [setup_id]

    signal = StrategySignal(
        market_state=market_state,
        setup_id=setup_id,
        direction=direction,
        probability=probability,
        confidence=confidence,
        expected_edge_bps=expected_edge_bps,
        expected_cost_bps=expected_cost_bps,
        ev_after_costs_bps=ev_after_costs_bps,
        expected_fill_prob=max(0.0, min(1.0, fill_prob)),
        time_horizon_sec=time_horizon_sec,
        invalidations=invalidations,
        order_intent=order_intent,
        tags=tags,
    )

    logger.info(
        "playbook_signal setup_id=%s market_id=%s probability=%.3f confidence=%.3f expected_cost_bps=%.1f expected_fill_prob=%.2f features=%s",
        setup_id,
        market_id,
        signal.probability,
        signal.confidence,
        signal.expected_cost_bps,
        signal.expected_fill_prob,
        chosen.features,
    )
    return signal
