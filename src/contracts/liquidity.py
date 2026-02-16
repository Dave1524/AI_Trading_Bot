"""Liquidity contracts (STRAT-004)."""

from dataclasses import dataclass, asdict, field
from typing import Optional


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


@dataclass
class SlippageRecord:
    """Per-trade slippage record for rolling window monitoring (STRAT-004 §5)."""
    trade_id: str
    expected_fill_price: float
    actual_fill_price: float
    slippage_pct: float  # abs(actual - expected) / expected

    @classmethod
    def from_prices(cls, trade_id: str, expected: float, actual: float) -> "SlippageRecord":
        if expected <= 0:
            slippage_pct = 0.0
        else:
            slippage_pct = abs(actual - expected) / expected
        return cls(
            trade_id=trade_id,
            expected_fill_price=expected,
            actual_fill_price=actual,
            slippage_pct=slippage_pct,
        )


@dataclass
class LiquidityCheckResult:
    """Output of liquidity eligibility check (STRAT-004 §5 API contract)."""
    allowed: bool
    reason: str  # "" if allowed, else description
    capped_size: Optional[float] = None  # reduced position size if cap applied
