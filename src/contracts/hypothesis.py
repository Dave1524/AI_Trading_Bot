"""Hypothesis and validation contracts (STRAT-001)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .enums import MarketState

if TYPE_CHECKING:
    from .liquidity import LiquiditySnapshot

# Setup registry: MVP setup_ids per STRAT-001 FR-10; max 5 setups.
# odds_lag added so the odds-lag hypothesis has a valid setup_id (FR-11).
SETUP_IDS = ("odds_lag", "wyckoff_spring", "upthrust", "bos_retest")
SETUP_REGISTRY: frozenset[str] = frozenset(SETUP_IDS)

# Hypothesis IDs for the three MVP hypotheses
HYPOTHESIS_ODDS_LAG = "odds_lag"
HYPOTHESIS_WYCKOFF_SPRING = "wyckoff_spring"
HYPOTHESIS_WYCKOFF_UPTHRUST = "upthrust"
HYPOTHESIS_BOS_RETEST = "bos_retest"


def is_valid_setup_id(setup_id: str) -> bool:
    """Return True if setup_id is in the registry."""
    return setup_id in SETUP_REGISTRY


@dataclass
class Hypothesis:
    """Hypothesis definition: id, rules reference, required features, optional invalidation."""

    hypothesis_id: str
    detection_rules_ref: str
    required_features: tuple[str, ...]
    invalidation_conditions: str | None = None


@dataclass
class HypothesisResult:
    """Per-hypothesis evaluator output: active/inactive and measured features."""

    hypothesis_id: str
    active: bool
    features: dict[str, float]
    setup_id: str  # Must be in SETUP_REGISTRY (AC-06)


@dataclass
class ValidationRecord:
    """Validation record for backtester (SPEC-006); used for AC-02–AC-04."""

    hypothesis_id: str
    backtest_run_id: str
    paper_trade_window: str
    win_rate: float
    expected_edge_bps: float
    expected_cost_bps: float
    net_ev_bps: float
    sample_size: int


# Minimum sample size for validation sign-off (STRAT-001 §10 Q2; open — use constant for now)
VALIDATION_MIN_SAMPLE_SIZE = 500


def should_drop_hypothesis(record: ValidationRecord) -> bool:
    """Return True if hypothesis should be dropped (negative net EV over sufficient sample)."""
    if record.sample_size < VALIDATION_MIN_SAMPLE_SIZE:
        return False
    return record.net_ev_bps < 0.0


@dataclass
class HypothesisEvaluatorInput:
    """Input for hypothesis evaluator: market data + book state; caller builds from Redis/mocks."""

    market_id: str
    market_state: MarketState | None
    mid_price: float
    best_bid: float
    best_ask: float
    imbalance: float  # [0.0, 1.0] bid_vol / (bid_vol + ask_vol)
    price_series: list[tuple[float, float]]  # (timestamp, price) oldest first
    liquidity_snapshot: LiquiditySnapshot | None = None
