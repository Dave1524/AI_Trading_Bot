"""Canonical frozen types for unified venue adapters (not HL/Poly contracts)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class UnifiedSignal:
    venue: str
    symbol: str
    direction: str
    confidence: float
    price: float
    size: float
    setup_id: str
    timestamp_ms: int


@dataclass(frozen=True)
class UnifiedPosition:
    venue: str
    symbol: str
    direction: str
    size: float
    entry_price: float
    unrealized_pnl: float


@dataclass(frozen=True)
class RiskDecision:
    """Unified risk gate result (distinct from risk.hl_limits.RiskDecision)."""

    approved: bool
    reason: str
    max_size: float


@dataclass(frozen=True)
class UnifiedOrder:
    venue: str
    symbol: str
    direction: str
    size: float
    price: float
    order_type: str
    signal_id: str


@dataclass(frozen=True)
class OrderResult:
    filled: bool
    fill_price: float | None
    size: float
    reject_reason: str | None
