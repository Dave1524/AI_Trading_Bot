"""Strategy signal contracts (STRAT-002)."""

from dataclasses import dataclass, field
from .enums import MarketState, OrderIntent


@dataclass
class InvalidationRules:
    price_below: float | None = None
    price_above: float | None = None
    time_expiry_sec: int = 0
    time_in_trade_exit_sec: int = 0
    volatility_exceeds_atr_mult: float | None = None

    def to_dict(self) -> dict:
        return {
            "price_below": str(self.price_below) if self.price_below is not None else "",
            "price_above": str(self.price_above) if self.price_above is not None else "",
            "time_expiry_sec": str(self.time_expiry_sec),
            "time_in_trade_exit_sec": str(self.time_in_trade_exit_sec),
            "volatility_exceeds_atr_mult": str(self.volatility_exceeds_atr_mult) if self.volatility_exceeds_atr_mult is not None else "",
        }

    @classmethod
    def from_dict(cls, data: dict) -> "InvalidationRules":
        return cls(
            price_below=float(data["price_below"]) if data.get("price_below") else None,
            price_above=float(data["price_above"]) if data.get("price_above") else None,
            time_expiry_sec=int(data.get("time_expiry_sec", 0)),
            time_in_trade_exit_sec=int(data.get("time_in_trade_exit_sec", 0)),
            volatility_exceeds_atr_mult=float(data["volatility_exceeds_atr_mult"]) if data.get("volatility_exceeds_atr_mult") else None,
        )


@dataclass
class StrategySignal:
    market_state: MarketState
    setup_id: str  # wyckoff_spring, upthrust, bos_retest
    direction: str  # YES | NO
    probability: float  # [0.0, 1.0]
    confidence: float  # [0.0, 1.0]
    expected_edge_bps: float
    expected_cost_bps: float
    ev_after_costs_bps: float  # expected_edge_bps - expected_cost_bps
    expected_fill_prob: float  # [0.0, 1.0]
    time_horizon_sec: int
    invalidations: InvalidationRules
    order_intent: OrderIntent
    tags: list[str] = field(default_factory=list)

    def to_redis_hash(self) -> dict[str, str]:
        h: dict[str, str] = {
            "market_state": self.market_state.value,
            "setup_id": self.setup_id,
            "direction": self.direction,
            "probability": str(self.probability),
            "confidence": str(self.confidence),
            "expected_edge_bps": str(self.expected_edge_bps),
            "expected_cost_bps": str(self.expected_cost_bps),
            "ev_after_costs_bps": str(self.ev_after_costs_bps),
            "expected_fill_prob": str(self.expected_fill_prob),
            "time_horizon_sec": str(self.time_horizon_sec),
            "order_intent": self.order_intent.value,
            "tags": ",".join(self.tags),
        }
        inv = self.invalidations.to_dict()
        for k, v in inv.items():
            h[f"inv_{k}"] = v
        return h

    @classmethod
    def from_redis_hash(cls, data: dict[str, str]) -> "StrategySignal":
        inv_data = {}
        for k in list(data.keys()):
            if k.startswith("inv_"):
                inv_data[k[4:]] = data[k]

        tags_raw = data.get("tags", "")
        tags = [t for t in tags_raw.split(",") if t]

        return cls(
            market_state=MarketState(data["market_state"]),
            setup_id=data["setup_id"],
            direction=data["direction"],
            probability=float(data["probability"]),
            confidence=float(data["confidence"]),
            expected_edge_bps=float(data["expected_edge_bps"]),
            expected_cost_bps=float(data["expected_cost_bps"]),
            ev_after_costs_bps=float(data["ev_after_costs_bps"]),
            expected_fill_prob=float(data["expected_fill_prob"]),
            time_horizon_sec=int(data["time_horizon_sec"]),
            order_intent=OrderIntent(data["order_intent"]),
            invalidations=InvalidationRules.from_dict(inv_data),
            tags=tags,
        )
