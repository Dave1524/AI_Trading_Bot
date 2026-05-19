"""Neutral unified-venue adapter interfaces (no contracts / no venue-specific imports)."""

from .interfaces import (
    ExecutionAdapter,
    MarketListSource,
    RiskSource,
    SignalSource,
)
from .types import (
    OrderResult,
    RiskDecision,
    UnifiedOrder,
    UnifiedPosition,
    UnifiedSignal,
)
from .venue_router import VenueExecutionRouter

__all__ = [
    "ExecutionAdapter",
    "MarketListSource",
    "OrderResult",
    "RiskDecision",
    "SignalSource",
    "UnifiedOrder",
    "UnifiedPosition",
    "UnifiedSignal",
    "VenueExecutionRouter",
]
