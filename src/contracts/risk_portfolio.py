"""Risk portfolio state contract (SPEC-000 §5.1, SPEC-003).

Writer: Risk Manager. Reader: Executor.
"""

from dataclasses import dataclass
from typing import Literal


@dataclass
class RiskPortfolioState:
    """State written to risk:portfolio Hash. Executor reads before placing orders."""

    status: Literal["approved", "veto"]
    max_size_pct: float
    reason: str  # daily_cap | cooldown | drawdown_circuit_breaker | size_cap | liquidity | stale | ok
    timestamp: float

    def to_redis_hash(self) -> dict[str, str]:
        return {
            "status": self.status,
            "max_size_pct": str(self.max_size_pct),
            "reason": self.reason,
            "timestamp": str(self.timestamp),
        }

    @classmethod
    def from_redis_hash(cls, data: dict[str, str]) -> "RiskPortfolioState":
        status = data["status"]
        assert status in ("approved", "veto"), f"invalid status: {status}"
        return cls(
            status=status,
            max_size_pct=float(data["max_size_pct"]),
            reason=data["reason"],
            timestamp=float(data["timestamp"]),
        )
