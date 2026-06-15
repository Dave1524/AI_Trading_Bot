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

# Default family bucket for any symbol absent from the family map (M3.2).
# Mirrors DEFAULT_SECTOR: an unclassified strategy is still counted (under one
# bucket), never dropped. The agent maps each position's setup_id → family via
# AllocationConfig.families / DEFAULT_FAMILIES before calling compute_heat.
DEFAULT_FAMILY = "unknown"

_DEFAULT_MAX_PORTFOLIO_HEAT_R = 4.0
_DEFAULT_MAX_SECTOR_HEAT_R = 2.0
# M3.2 family/correlation heat cap (S13 default mirrors max_sector_heat_R: 2.0R).
_DEFAULT_MAX_FAMILY_HEAT_R = 2.0


@dataclass(frozen=True)
class HeatSnapshot:
    """Immutable aggregate of open-book risk in R-units (SPEC-009 S10.1/S10.2 + M3.2).

    ``sector_heat`` and ``family_heat`` are two independent groupings of the SAME
    per-position R: sector = asset correlation (BTC/ETH = large_cap), family =
    strategy correlation (trend_continuation + breakout = momentum). A trade is
    gated against both axes.
    """

    portfolio_heat_R: float
    sector_heat: dict[str, float]   # {sector_label: sum_R}
    per_position_R: dict[str, float]  # {symbol: R_value}
    family_heat: dict[str, float]   # {family_label: sum_R}  (M3.2)


def _safe_snapshot() -> HeatSnapshot:
    """A zeros snapshot — returned when the positions dict cannot be aggregated."""
    return HeatSnapshot(
        portfolio_heat_R=0.0, sector_heat={}, per_position_R={}, family_heat={}
    )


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
        self._max_family_heat_R: float = config.get(
            "max_family_heat_R", _DEFAULT_MAX_FAMILY_HEAT_R
        )

    def compute_heat(
        self,
        positions: dict,
        risk_per_trade_pct: float,
        capital_usd: float,
        sector_assignments: dict[str, str],
        family_assignments: dict[str, str] | None = None,
    ) -> HeatSnapshot:
        """Build per-position R + portfolio/sector/family sums (S10.1/S10.2 + M3.2).

        ``positions`` shape (from ``hl:executor:positions``):
            {symbol: {"side": str, "size": float, "entry_px": float, "stop_px"?: float}}

        ``family_assignments`` maps symbol → strategy family (built by the agent
        from each position's setup_id). Omitted/None → every position falls into
        DEFAULT_FAMILY, exactly mirroring the unmapped-sector behaviour. Families
        are an INDEPENDENT axis alongside sectors — both are summed from the same
        per-position R, neither replaces the other.

        FAIL-OPEN: any exception (corrupt dict, zero R-denominator) -> a zeros
        snapshot; this never raises.
        """
        family_assignments = family_assignments or {}
        try:
            r_dollar_value = risk_per_trade_pct * capital_usd
            if r_dollar_value <= 0:
                return _safe_snapshot()

            per_position_R: dict[str, float] = {}
            sector_heat: dict[str, float] = {}
            family_heat: dict[str, float] = {}
            for symbol, position in positions.items():
                r_value = _position_r(position, r_dollar_value)
                per_position_R[symbol] = r_value
                sector = sector_assignments.get(symbol, DEFAULT_SECTOR)
                sector_heat[sector] = sector_heat.get(sector, 0.0) + r_value
                family = family_assignments.get(symbol, DEFAULT_FAMILY)
                family_heat[family] = family_heat.get(family, 0.0) + r_value

            portfolio_heat_R = sum(per_position_R.values())
            return HeatSnapshot(
                portfolio_heat_R=portfolio_heat_R,
                sector_heat=sector_heat,
                per_position_R=per_position_R,
                family_heat=family_heat,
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

    def check_family_heat(
        self,
        family_positions_r: dict[str, float],
        new_trade_r: float,
        new_family: str,
        max_family_heat_R: float | None = None,
    ) -> RiskDecision:
        """Gate (M3.2): one strategy family's open R + new trade R must not exceed the cap.

        Correlation via family tags — trend_continuation and breakout share the
        "momentum" family, so two concurrent LONG momentum setups count together
        even while each passes its own per-position cap. ``family_positions_r`` is
        the per-family R map (from ``compute_heat(...).family_heat``); only the
        ``new_family`` bucket gates the new trade.

        ``max_family_heat_R`` defaults to the engine's configured cap when not
        supplied (the agent passes the live ``allocator_max_family_heat_R`` knob).

        FAIL-OPEN: any exception -> approved=True, reason="gate_error" (house style
        — a heat-calc error must not block trading).
        """
        try:
            cap = self._max_family_heat_R if max_family_heat_R is None else max_family_heat_R
            family_r = family_positions_r.get(new_family, 0.0)
            if family_r + new_trade_r > cap:
                return RiskDecision(approved=False, reason="family_heat_exceeded")
            return RiskDecision(approved=True, reason="ok")
        except Exception:
            logger.warning("check_family_heat: unexpected error; defaulting approved=True", exc_info=True)
            return RiskDecision(approved=True, reason="gate_error")

    def check_concurrency(
        self,
        open_setup_ids,
        new_setup_id: str,
        max_concurrent: int,
    ) -> RiskDecision:
        """Gate (M3.2): cap the number of DISTINCT active setups in the book.

        Guards capital fragmentation from the risk side (the allocator enforces
        the same cap from the allocation side — defense in depth). A *new distinct*
        setup is rejected once the book already holds ``max_concurrent`` distinct
        setups; a *same-setup add* (already open) is never blocked — scaling an
        existing strategy does not add a concurrent bet.

        ``open_setup_ids`` may be a set or list; duplicates collapse to distinct.

        FAIL-OPEN: any exception -> approved=True, reason="gate_error".
        """
        try:
            distinct = set(open_setup_ids)
            if new_setup_id in distinct:
                return RiskDecision(approved=True, reason="ok")
            if len(distinct) >= max_concurrent:
                return RiskDecision(approved=False, reason="concurrency_cap_exceeded")
            return RiskDecision(approved=True, reason="ok")
        except Exception:
            logger.warning("check_concurrency: unexpected error; defaulting approved=True", exc_info=True)
            return RiskDecision(approved=True, reason="gate_error")
