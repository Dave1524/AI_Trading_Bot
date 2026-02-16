"""Shared enumerations for PolyScalper AI."""

from enum import Enum


class MarketState(str, Enum):
    RANGE = "RANGE"
    TREND_UP = "TREND_UP"
    TREND_DOWN = "TREND_DOWN"
    VOLATILITY_EXPANSION = "VOLATILITY_EXPANSION"
    VOLATILITY_COMPRESSION = "VOLATILITY_COMPRESSION"


class OrderIntent(str, Enum):
    MAKER_LIMIT = "MAKER_LIMIT"
    TAKER_MARKET = "TAKER_MARKET"
    TAKER_LIMIT = "TAKER_LIMIT"


class TradeOutcome(str, Enum):
    WIN = "win"
    LOSS = "loss"
    ABSTAIN = "abstain"


class ExitReasonCode(str, Enum):
    """STRAT-005 FR-08: exit reason for every trade."""
    FILLED_TP = "filled_tp"
    FILLED_SL = "filled_sl"
    TIME_STOP = "time_stop"
    INVALIDATION = "invalidation"
    MANUAL = "manual"
    ERROR = "error"


class AgentStatus(str, Enum):
    INIT = "INIT"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    HALTED = "HALTED"
    STOPPED = "STOPPED"
