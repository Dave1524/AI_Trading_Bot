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
    # M0.5: the strategy's declared exit behaviour as an opaque JSON string
    # ("" = none declared) — venue-neutral; HL parses it into a ManagementProfile.
    management_profile: str = ""
    # M1 forward-compatibility: strategies write stop_px/targets/rationale into the
    # hl:signals stream (see strategy.base.publish_signal). These fields are NOT
    # present here yet — the risk agent derives stop/target from ATR+regime
    # (_compute_stop_plan/_compute_target_plan in risk.hl_risk_agent). Add
    # stop_px/targets/rationale here (and parse them in HLSignalSource.get_signals)
    # when the risk agent should prefer the strategy's hint over its own planner.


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
