"""STRAT-004: Liquidity awareness — eligibility checks, slippage tracking, per-market config."""

from .checker import check_eligibility, cap_position_size, estimate_impact_pct
from .slippage_tracker import SlippageTracker

__all__ = [
    "check_eligibility",
    "cap_position_size",
    "estimate_impact_pct",
    "SlippageTracker",
]
