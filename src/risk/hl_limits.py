"""HL-PR-09: Risk hard gates for Hyperliquid perps — daily loss, position size, exposure."""

import logging
import math
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RiskDecision:
    """Result from any HL risk gate. Never raises — always returns a decision."""

    approved: bool
    reason: str


class HLRiskLimits:
    """Hard gates for HL position sizing and loss limits.

    All methods return RiskDecision — they never raise exceptions.
    """

    def __init__(self, config: dict) -> None:
        self._daily_loss_cap_pct: float = config.get("daily_loss_cap_pct", 0.03)
        self._max_position_pct: float = config.get("max_position_pct", 0.05)
        self._max_total_exposure_pct: float = config.get("max_total_exposure_pct", 0.20)

    def check_daily_loss(self, realized_pnl_usd: float, capital_usd: float) -> RiskDecision:
        """Gate: daily realized loss must not exceed daily_loss_cap_pct of capital."""
        try:
            if capital_usd <= 0:
                return RiskDecision(approved=True, reason="no_capital")
            if math.isnan(realized_pnl_usd) or math.isnan(capital_usd):
                return RiskDecision(approved=True, reason="gate_error")
            cap_usd = self._daily_loss_cap_pct * capital_usd
            if realized_pnl_usd <= -cap_usd:
                return RiskDecision(approved=False, reason="daily_loss_cap")
            return RiskDecision(approved=True, reason="ok")
        except Exception:
            logger.warning("check_daily_loss: unexpected error; defaulting approved=True", exc_info=True)
            return RiskDecision(approved=True, reason="gate_error")

    def check_position_size(self, size_usd: float, capital_usd: float) -> RiskDecision:
        """Gate: a single position must not exceed max_position_pct of capital."""
        try:
            cap_usd = self._max_position_pct * capital_usd
            if size_usd > cap_usd:
                return RiskDecision(approved=False, reason="position_too_large")
            return RiskDecision(approved=True, reason="ok")
        except Exception:
            logger.warning("check_position_size: unexpected error; defaulting approved=True", exc_info=True)
            return RiskDecision(approved=True, reason="gate_error")

    def check_exposure(
        self,
        open_positions: list,
        new_size_usd: float,
        capital_usd: float,
    ) -> RiskDecision:
        """Gate: sum of open + new position sizes must not exceed max_total_exposure_pct."""
        try:
            total = sum(open_positions) + new_size_usd
            cap_usd = self._max_total_exposure_pct * capital_usd
            if total > cap_usd:
                return RiskDecision(approved=False, reason="exposure_exceeded")
            return RiskDecision(approved=True, reason="ok")
        except Exception:
            logger.warning("check_exposure: unexpected error; defaulting approved=True", exc_info=True)
            return RiskDecision(approved=True, reason="gate_error")
