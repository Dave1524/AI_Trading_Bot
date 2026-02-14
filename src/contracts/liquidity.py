"""Liquidity contracts (STRAT-004)."""

from dataclasses import dataclass, asdict, field


@dataclass
class LiquiditySnapshot:
    mid_price: float
    available_liquidity_usd: float  # liquidity within 2% of mid
    depth_bps: float  # aggregate depth in bps from mid
    imbalance: float  # [0.0, 1.0] bid_vol / (bid_vol + ask_vol)
    depth_l2_breakdown: dict | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        if d["depth_l2_breakdown"] is None:
            del d["depth_l2_breakdown"]
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "LiquiditySnapshot":
        data = dict(data)
        for k in ("mid_price", "available_liquidity_usd", "depth_bps", "imbalance"):
            if k in data:
                data[k] = float(data[k])
        if "depth_l2_breakdown" not in data:
            data["depth_l2_breakdown"] = None
        return cls(**data)


@dataclass
class LiquidityConfig:
    min_liquidity_usd: float = 5000.0
    max_position_pct_of_liquidity: float = 0.01
    max_impact_pct: float = 0.005
    slippage_rolling_window_trades: int = 50
    slippage_alert_pct: float = 0.01
    liquidity_increase_on_breach_multiplier: float = 1.25
