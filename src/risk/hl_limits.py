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


# Default hold horizon (hours) for the ADVISORY funding screen inside
# check_perps_guards. Funding never blocks, so this default cannot flip the
# approve/reject result; the real hold comes from the target layer in Story 04.
_FUNDING_HOLD_HOURS_DEFAULT = 1.0


def _all_finite(*values: float) -> bool:
    """True only when every value is a finite number (rejects NaN / inf)."""
    return all(math.isfinite(v) for v in values)


class HLRiskLimits:
    """Hard gates for HL position sizing and loss limits.

    All methods return RiskDecision — they never raise exceptions.
    """

    def __init__(self, config: dict) -> None:
        self._daily_loss_cap_pct: float = config.get("daily_loss_cap_pct", 0.03)
        self._max_position_pct: float = config.get("max_position_pct", 0.05)
        self._max_total_exposure_pct: float = config.get("max_total_exposure_pct", 0.20)
        # SPEC-009 S6 perps guards (Story 05)
        self._liq_buffer_mult: float = config.get("liq_buffer_mult", 2.5)
        self._funding_r_threshold: float = config.get("funding_r_threshold", 0.20)
        self._maintenance_margin_rate: float = config.get("maintenance_margin_rate", 0.005)
        # SPEC-009 S10 portfolio + sector heat (Story 07). Mirror the limits on
        # self so unit tests can assert HLRiskLimits({}) carries the S13 defaults,
        # and hand the same config to the engine that owns the gate logic.
        # Lazy import avoids a circular dependency: portfolio_heat imports
        # RiskDecision from this module.
        from risk.portfolio_heat import PortfolioHeatEngine

        self._max_portfolio_heat_R: float = config.get("max_portfolio_heat_R", 4.0)
        self._max_sector_heat_R: float = config.get("max_sector_heat_R", 2.0)
        self._heat_engine = PortfolioHeatEngine(config)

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

    def check_perps_guards(
        self,
        entry_px: float,
        stop_px: float,
        size_usd: float,
        capital_usd: float,
        side,
        features: dict,
    ) -> RiskDecision:
        """Bundle the BLOCKING liquidation-buffer gate and the ADVISORY funding screen (S6).

        Returns the first failure; approved=True "ok" only if all gates pass.
        features empty/None -> approved=False "features_unavailable".
        FAIL-CLOSED: never raises; any error -> approved=False "gate_error"
        (deliberately diverges from the fail-open default of the other gates —
        a leveraged position whose liquidation buffer cannot be confirmed is
        unacceptable).
        """
        if not features:
            return RiskDecision(approved=False, reason="features_unavailable")
        try:
            if not _all_finite(entry_px, stop_px, size_usd, capital_usd):
                return RiskDecision(approved=False, reason="gate_error")
            return self._run_perps_gates(entry_px, stop_px, size_usd, capital_usd, side, features)
        except Exception:
            logger.warning("check_perps_guards: unexpected error; failing closed", exc_info=True)
            return RiskDecision(approved=False, reason="gate_error")

    def _run_perps_gates(
        self,
        entry_px: float,
        stop_px: float,
        size_usd: float,
        capital_usd: float,
        side,
        features: dict,
    ) -> RiskDecision:
        """Compute liq price, run the blocking buffer gate, then the advisory funding screen."""
        from risk.hl_perps_guard import (
            check_funding_bias,
            check_liquidation_buffer,
            compute_liquidation_price,
        )

        # [VERIFY] cross-margin proxy; true isolated HL leverage arrives in Story 06.
        leverage = size_usd / capital_usd
        liq_px = compute_liquidation_price(entry_px, side, leverage, self._maintenance_margin_rate)
        liq_decision = check_liquidation_buffer(entry_px, stop_px, liq_px, side, self._liq_buffer_mult)
        if not liq_decision.approved:
            return liq_decision
        # Funding is advisory: compute it (so the path is exercised) but never block on it.
        check_funding_bias(
            funding_rate=float(features.get("funding_rate", 0.0)),
            hold_hours=_FUNDING_HOLD_HOURS_DEFAULT,
            entry_px=entry_px,
            stop_px=stop_px,
            size_units=size_usd / entry_px,
            notional_usd=size_usd,
            funding_r_threshold=self._funding_r_threshold,
        )
        return RiskDecision(approved=True, reason="ok")

    def check_portfolio_heat(
        self,
        open_positions_r: list,
        new_trade_r: float,
    ) -> RiskDecision:
        """Gate (S10.3): sum(open R) + new trade R must not exceed max_portfolio_heat_R.

        Thin delegate to PortfolioHeatEngine (which owns the fail-open logic).
        reason: "ok" | "portfolio_heat_exceeded" | "gate_error".
        """
        return self._heat_engine.check_portfolio_heat(open_positions_r, new_trade_r)

    def check_sector_heat(
        self,
        sector_positions_r: list,
        new_trade_r: float,
    ) -> RiskDecision:
        """Gate (S10.3): sum(sector R) + new trade R must not exceed max_sector_heat_R.

        Thin delegate to PortfolioHeatEngine (which owns the fail-open logic).
        reason: "ok" | "sector_heat_exceeded" | "gate_error".
        """
        return self._heat_engine.check_sector_heat(sector_positions_r, new_trade_r)

    def check_family_heat(
        self,
        family_positions_r: dict,
        new_trade_r: float,
        new_family: str,
        max_family_heat_R: float | None = None,
    ) -> RiskDecision:
        """Gate (M3.2): a single strategy family's open R + new trade R must not exceed the cap.

        Thin delegate to PortfolioHeatEngine (which owns the fail-open logic).
        reason: "ok" | "family_heat_exceeded" | "gate_error".
        """
        return self._heat_engine.check_family_heat(
            family_positions_r, new_trade_r, new_family, max_family_heat_R
        )

    def check_concurrency(
        self,
        open_setup_ids,
        new_setup_id: str,
        max_concurrent: int,
    ) -> RiskDecision:
        """Gate (M3.2): cap the number of DISTINCT active setups (capital-fragmentation floor).

        Thin delegate to PortfolioHeatEngine (which owns the fail-open logic).
        reason: "ok" | "concurrency_cap_exceeded" | "gate_error".
        """
        return self._heat_engine.check_concurrency(
            open_setup_ids, new_setup_id, max_concurrent
        )

    def compute_heat(
        self,
        positions: dict,
        risk_per_trade_pct: float,
        capital_usd: float,
        sector_assignments: dict,
        family_assignments: dict | None = None,
    ):
        """Aggregate the open book into R-heat (S10.1/S10.2 + M3.2) — delegate to the engine.

        Returns a HeatSnapshot (per_position_R + sector_heat + family_heat). Fail-open
        zeros on a corrupt positions dict. Story 06 wires this into HLRiskAgent's live
        heat gate; ``positions`` is the parsed ``hl:executor:positions`` dict (each value
        may carry a ``stop_px`` — a position without one counts as 1R, the conservative
        default). ``family_assignments`` (M3.2) maps symbol → strategy family for the
        parallel family-heat axis; None leaves every position under DEFAULT_FAMILY.
        """
        return self._heat_engine.compute_heat(
            positions, risk_per_trade_pct, capital_usd, sector_assignments, family_assignments
        )
