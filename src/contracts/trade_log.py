"""Trade log contract (SPEC-004)."""

from dataclasses import dataclass
from .enums import OrderIntent, TradeOutcome


@dataclass
class TradeLog:
    market_id: str
    direction: str  # YES | NO
    size: float
    outcome: TradeOutcome
    pnl_pct: float
    timestamp_placed: float  # epoch
    expected_cost_bps: float
    realized_cost_bps: float
    order_intent: OrderIntent
    filled: bool
    timestamp_fill: float | None = None

    def to_redis_hash(self) -> dict[str, str]:
        return {
            "market_id": self.market_id,
            "direction": self.direction,
            "size": str(self.size),
            "outcome": self.outcome.value,
            "pnl_pct": str(self.pnl_pct),
            "timestamp_placed": str(self.timestamp_placed),
            "expected_cost_bps": str(self.expected_cost_bps),
            "realized_cost_bps": str(self.realized_cost_bps),
            "order_intent": self.order_intent.value,
            "filled": str(int(self.filled)),
            "timestamp_fill": str(self.timestamp_fill) if self.timestamp_fill is not None else "",
        }

    @classmethod
    def from_redis_hash(cls, data: dict[str, str]) -> "TradeLog":
        return cls(
            market_id=data["market_id"],
            direction=data["direction"],
            size=float(data["size"]),
            outcome=TradeOutcome(data["outcome"]),
            pnl_pct=float(data["pnl_pct"]),
            timestamp_placed=float(data["timestamp_placed"]),
            expected_cost_bps=float(data["expected_cost_bps"]),
            realized_cost_bps=float(data["realized_cost_bps"]),
            order_intent=OrderIntent(data["order_intent"]),
            filled=bool(int(data["filled"])),
            timestamp_fill=float(data["timestamp_fill"]) if data.get("timestamp_fill") else None,
        )
