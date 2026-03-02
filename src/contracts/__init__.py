"""PolyScalper AI shared contracts — single source of truth for all data shapes."""

from .enums import MarketState, OrderIntent, TradeOutcome, ExitReasonCode, AgentStatus
from .cost_model import CostModelInput, CostModelOutput
from .liquidity import LiquiditySnapshot, LiquidityConfig, SlippageRecord, LiquidityCheckResult
from .signal import StrategySignal, InvalidationRules
from .trade_log import TradeLog
from .risk_portfolio import RiskPortfolioState
from .narrative_signal import (
    NarrativeSignal,
    BIAS_YES,
    BIAS_NO,
    BIAS_NEUTRAL,
    VALID_BIASES,
    SOURCE_LLM,
    SOURCE_SEMANTIC,
    SOURCE_FALLBACK,
    VALID_SOURCES,
)
from .learner_weights import LearnerWeights, WEIGHT_TA, WEIGHT_NARRATIVE, WEIGHT_LEARNER, WEIGHT_KEYS
from .success_metrics import (
    WinRateMetric,
    ProfitabilityMetric,
    CostPerTradeMetric,
    LearningImprovementMetric,
    ReliabilityMetric,
    DailyTradesMetric,
)
from .hypothesis import (
    SETUP_IDS,
    SETUP_REGISTRY,
    Hypothesis,
    HypothesisResult,
    ValidationRecord,
    HypothesisEvaluatorInput,
    is_valid_setup_id,
    should_drop_hypothesis,
    VALIDATION_MIN_SAMPLE_SIZE,
    HYPOTHESIS_ODDS_LAG,
    HYPOTHESIS_WYCKOFF_SPRING,
    HYPOTHESIS_WYCKOFF_UPTHRUST,
    HYPOTHESIS_BOS_RETEST,
)
from .latency_event import LatencyEvent

__all__ = [
    "MarketState",
    "OrderIntent",
    "TradeOutcome",
    "ExitReasonCode",
    "AgentStatus",
    "CostModelInput",
    "CostModelOutput",
    "LiquiditySnapshot",
    "LiquidityConfig",
    "SlippageRecord",
    "LiquidityCheckResult",
    "StrategySignal",
    "InvalidationRules",
    "TradeLog",
    "RiskPortfolioState",
    "NarrativeSignal",
    "BIAS_YES",
    "BIAS_NO",
    "BIAS_NEUTRAL",
    "VALID_BIASES",
    "SOURCE_LLM",
    "SOURCE_SEMANTIC",
    "SOURCE_FALLBACK",
    "VALID_SOURCES",
    "SETUP_IDS",
    "SETUP_REGISTRY",
    "Hypothesis",
    "HypothesisResult",
    "ValidationRecord",
    "HypothesisEvaluatorInput",
    "is_valid_setup_id",
    "should_drop_hypothesis",
    "VALIDATION_MIN_SAMPLE_SIZE",
    "HYPOTHESIS_ODDS_LAG",
    "HYPOTHESIS_WYCKOFF_SPRING",
    "HYPOTHESIS_WYCKOFF_UPTHRUST",
    "HYPOTHESIS_BOS_RETEST",
    "LearnerWeights",
    "WEIGHT_TA",
    "WEIGHT_NARRATIVE",
    "WEIGHT_LEARNER",
    "WEIGHT_KEYS",
    "WinRateMetric",
    "ProfitabilityMetric",
    "CostPerTradeMetric",
    "LearningImprovementMetric",
    "ReliabilityMetric",
    "DailyTradesMetric",
    "LatencyEvent",
]
