"""Portfolio + sector heat engine (SPEC-009 S10).

Crypto assets (BTC, ETH, SOL, ...) are highly correlated, so a nominal "1R per
trade" tally understates true simultaneous drawdown risk in a correlated
sell-off. This module aggregates the open book into R-units and exposes two
pure gates that cap total open heat (S10.1) and per-sector heat (S10.2).

PURE: no Redis, no agent, no side effects. ``HLRiskLimits`` owns the thin
``check_portfolio_heat`` / ``check_sector_heat`` wrappers (S10.3); the agent
wiring (reading ``hl:executor:positions``, writing feedback) is Story 06.

R formula (S10.1):
    R_i = |entry_px - stop_px| * size_units / (risk_per_trade_pct * capital_usd)
Fallback (Snag #36 guard): when ``stop_px`` is missing, R_i = 1.0 — an
unprotected position is at least as risky as a fully-stopped one. We do NOT
guard on stop_px presence (that would regress to the empty-playbook block).

Sector grouping (S10.2):
    sector = sector_assignments.get(symbol, DEFAULT_SECTOR)
Unmapped symbols are still counted, under the ``DEFAULT_SECTOR`` bucket.

Limits (S13 defaults): max_portfolio_heat_R = 4.0, max_sector_heat_R = 2.0.

Fail-safe (S9, matches HLRiskLimits.check_exposure): FAIL-OPEN. ``compute_heat``
on a corrupt positions dict returns a zeros snapshot; the gates return
``RiskDecision(approved=True, reason="gate_error")`` on any exception.

v2 extension point: ``compute_heat`` groups purely by a static sector map. A
future version may replace the static map with a live correlation matrix /
marginal-VaR estimate (set heat from eigen-exposure rather than naive R sums)
without changing the gate signatures — the gates consume plain R-lists, so the
correlation model is fully encapsulated in how those lists are built here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from risk.hl_limits import RiskDecision

logger = logging.getLogger(__name__)

# Default sector bucket for any symbol absent from the sector map (S10.2).
# Unmapped symbols are STILL counted — a single bucket is the conservative
# assumption given high crypto correlation.
DEFAULT_SECTOR = "other"

_DEFAULT_MAX_PORTFOLIO_HEAT_R = 4.0
_DEFAULT_MAX_SECTOR_HEAT_R = 2.0


@dataclass(frozen=True)
class HeatSnapshot:
    """Immutable aggregate of open-book risk in R-units (SPEC-009 S10.1/S10.2)."""

    portfolio_heat_R: float
    sector_heat: dict[str, float]   # {sector_label: sum_R}
    per_position_R: dict[str, float]  # {symbol: R_value}


def _safe_snapshot() -> HeatSnapshot:
    """A zeros snapshot — returned when the positions dict cannot be aggregated."""
    return HeatSnapshot(portfolio_heat_R=0.0, sector_heat={}, per_position_R={})


def _position_r(position: dict, r_dollar_value: float) -> float:
    """R for one position (S10.1); fallback 1.0 when stop_px is absent.

    ``r_dollar_value`` is the USD value of 1R (``risk_per_trade_pct * capital``).
    """
    stop_px = position.get("stop_px")
    if stop_px is None:
        return 1.0
    stop_distance = abs(float(position["entry_px"]) - float(stop_px))
    size_units = abs(float(position["size"]))
    return stop_distance * size_units / r_dollar_value


class PortfolioHeatEngine:
    """Aggregates open positions into R-heat and gates new trades (SPEC-009 S10)."""

    def __init__(self, config: dict) -> None:
        self._max_portfolio_heat_R: float = config.get(
            "max_portfolio_heat_R", _DEFAULT_MAX_PORTFOLIO_HEAT_R
        )
        self._max_sector_heat_R: float = config.get(
            "max_sector_heat_R", _DEFAULT_MAX_SECTOR_HEAT_R
        )

    def compute_heat(
        self,
        positions: dict,
        risk_per_trade_pct: float,
        capital_usd: float,
        sector_assignments: dict[str, str],
    ) -> HeatSnapshot:
        """Build per-position R + portfolio/sector sums (S10.1/S10.2).

        ``positions`` shape (from ``hl:executor:positions``):
            {symbol: {"side": str, "size": float, "entry_px": float, "stop_px"?: float}}

        FAIL-OPEN: any exception (corrupt dict, zero R-denominator) -> a zeros
        snapshot; this never raises.
        """
        try:
            r_dollar_value = risk_per_trade_pct * capital_usd
            if r_dollar_value <= 0:
                return _safe_snapshot()

            per_position_R: dict[str, float] = {}
            sector_heat: dict[str, float] = {}
            for symbol, position in positions.items():
                r_value = _position_r(position, r_dollar_value)
                per_position_R[symbol] = r_value
                sector = sector_assignments.get(symbol, DEFAULT_SECTOR)
                sector_heat[sector] = sector_heat.get(sector, 0.0) + r_value

            portfolio_heat_R = sum(per_position_R.values())
            return HeatSnapshot(
                portfolio_heat_R=portfolio_heat_R,
                sector_heat=sector_heat,
                per_position_R=per_position_R,
            )
        except Exception:
            logger.warning("compute_heat: unexpected error; returning zeros snapshot", exc_info=True)
            return _safe_snapshot()

    def check_portfolio_heat(
        self,
        open_positions_r: list[float],
        new_trade_r: float,
    ) -> RiskDecision:
        """Gate: total open R + new trade R must not exceed max_portfolio_heat_R (S10.3).

        FAIL-OPEN: any exception -> approved=True, reason="gate_error".
        """
        try:
            total = sum(open_positions_r) + new_trade_r
            if total > self._max_portfolio_heat_R:
                return RiskDecision(approved=False, reason="portfolio_heat_exceeded")
            return RiskDecision(approved=True, reason="ok")
        except Exception:
            logger.warning("check_portfolio_heat: unexpected error; defaulting approved=True", exc_info=True)
            return RiskDecision(approved=True, reason="gate_error")

    def check_sector_heat(
        self,
        sector_positions_r: list[float],
        new_trade_r: float,
    ) -> RiskDecision:
        """Gate: sector open R + new trade R must not exceed max_sector_heat_R (S10.3).

        FAIL-OPEN: any exception -> approved=True, reason="gate_error".
        """
        try:
            total = sum(sector_positions_r) + new_trade_r
            if total > self._max_sector_heat_R:
                return RiskDecision(approved=False, reason="sector_heat_exceeded")
            return RiskDecision(approved=True, reason="ok")
        except Exception:
            logger.warning("check_sector_heat: unexpected error; defaulting approved=True", exc_info=True)
            return RiskDecision(approved=True, reason="gate_error")
