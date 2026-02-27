"""Trade log contract (SPEC-004, STRAT-005 FR-08)."""

from dataclasses import dataclass
from .enums import OrderIntent, TradeOutcome, ExitReasonCode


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
    # STRAT-005 FR-08: setup_id and exit_reason for every trade
    setup_id: str = "unknown"
    exit_reason_code: ExitReasonCode = ExitReasonCode.MANUAL
    # Per-trade USD cost for rolling cost-per-trade metric (STRAT-005 FR-03)
    gas_usd: float = 0.0
    llm_usd: float = 0.0
    # PR D: stable market key for dashboard aggregation (slug or derived; fallback to market_id)
    market_slug: str | None = None

    def to_redis_hash(self) -> dict[str, str]:
        out = {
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
            "setup_id": self.setup_id,
            "exit_reason_code": self.exit_reason_code.value,
            "gas_usd": str(self.gas_usd),
            "llm_usd": str(self.llm_usd),
        }
        if self.market_slug is not None:
            out["market_slug"] = self.market_slug
        return out

    @classmethod
    def from_redis_hash(cls, data: dict[str, str]) -> "TradeLog":
        # Backward compatibility: missing keys default per STRAT-005
        setup_id = data.get("setup_id", "unknown")
        exit_reason = data.get("exit_reason_code", ExitReasonCode.MANUAL.value)
        gas_usd = float(data["gas_usd"]) if data.get("gas_usd") not in (None, "") else 0.0
        llm_usd = float(data["llm_usd"]) if data.get("llm_usd") not in (None, "") else 0.0
        market_slug = data.get("market_slug") or None
        if market_slug == "":
            market_slug = None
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
            setup_id=setup_id,
            exit_reason_code=ExitReasonCode(exit_reason),
            gas_usd=gas_usd,
            llm_usd=llm_usd,
            market_slug=market_slug,
        )
