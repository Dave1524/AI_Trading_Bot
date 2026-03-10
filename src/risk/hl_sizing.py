"""HL-PR-09: Stop-distance position sizing for Hyperliquid perps."""

import logging
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class Signal(Protocol):
    """Minimal signal interface required for position sizing."""

    price: float


def compute_size(
    signal: Signal,
    capital_usd: float,
    atr: float | None,
    config: dict,
) -> float:
    """Compute position size using stop-distance sizing.

    Formula: raw_size = (risk_pct * capital_usd) / (k_atr * atr * signal.price)
    Capped at: capital_usd * max_position_pct

    Returns 0.0 if ATR is None, <= 0, or signal.price <= 0, or on any error.

    Config keys (all optional):
        risk_pct (default 0.01) — fraction of capital to risk per trade
        k_atr    (default 2.0)  — ATR multiplier for stop distance
        max_position_pct (default 0.05) — hard cap as fraction of capital
    """
    try:
        if atr is None or atr <= 0:
            return 0.0
        if signal.price <= 0:
            return 0.0

        risk_pct: float = float(config.get("risk_pct", 0.01))
        k_atr: float = float(config.get("k_atr", 2.0))
        max_position_pct: float = float(config.get("max_position_pct", 0.05))

        raw_size = (risk_pct * capital_usd) / (k_atr * atr * signal.price)
        cap = capital_usd * max_position_pct
        return min(raw_size, cap)
    except Exception:
        logger.warning("compute_size: unexpected error; returning 0.0", exc_info=True)
        return 0.0
