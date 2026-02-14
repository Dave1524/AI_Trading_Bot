"""Cost model contracts (STRAT-003)."""

from dataclasses import dataclass, asdict
from .enums import OrderIntent


@dataclass
class CostModelInput:
    book_depth_bps: float
    book_imbalance: float  # [0.0, 1.0] bid_vol / (bid_vol + ask_vol)
    order_size: float
    order_intent: OrderIntent  # MAKER_LIMIT | TAKER_MARKET | TAKER_LIMIT

    def to_dict(self) -> dict:
        d = asdict(self)
        d["order_intent"] = self.order_intent.value
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "CostModelInput":
        data = dict(data)
        data["order_intent"] = OrderIntent(data["order_intent"])
        return cls(**data)


@dataclass
class CostModelOutput:
    spread_bps: float
    fee_bps: float
    slippage_bps: float
    impact_bps: float
    gas_usd: float
    gas_bps: float
    expected_cost_bps: float  # sum of all bps components

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CostModelOutput":
        return cls(**{k: float(v) for k, v in data.items()})
