"""Unit tests for the Story-07 heat gates on ``HLRiskLimits`` (SPEC-009 S10.3).

Focus: that ``check_portfolio_heat`` / ``check_sector_heat`` delegate correctly
to ``PortfolioHeatEngine`` (identical results) and that ``HLRiskLimits({})``
carries the S13 defaults (max_portfolio_heat_R = 4.0, max_sector_heat_R = 2.0).

The broader ``HLRiskLimits`` gate suite (daily loss / position size / exposure /
perps guards) lives in ``test_hl_risk.py`` and ``test_hl_perps_guard.py``;
this file only adds the new heat-gate coverage so the wiring is exercised
through the public ``HLRiskLimits`` surface.

Authority: SPEC-009 S10.3 + S13 + the Story-07 RESOLVED FACTS.
"""

from __future__ import annotations

import pytest

from risk.hl_limits import HLRiskLimits, RiskDecision
from risk.portfolio_heat import PortfolioHeatEngine


# ---------------------------------------------------------------------------
# Defaults — HLRiskLimits({}) carries the S13 heat limits
# ---------------------------------------------------------------------------


def test_default_config_heat_limits() -> None:
    """HLRiskLimits({}) constructs and exposes the S13 defaults 4.0 / 2.0."""
    limits = HLRiskLimits({})
    assert limits._max_portfolio_heat_R == pytest.approx(4.0)
    assert limits._max_sector_heat_R == pytest.approx(2.0)


def test_default_config_portfolio_boundary() -> None:
    """Default portfolio limit is 4.0: 4.0 approved, just over rejects."""
    limits = HLRiskLimits({})
    assert limits.check_portfolio_heat([3.0], 1.0).approved is True            # == 4.0
    assert limits.check_portfolio_heat([3.0], 1.0001).approved is False        # > 4.0


def test_default_config_sector_boundary() -> None:
    """Default sector limit is 2.0: 2.0 approved, just over rejects."""
    limits = HLRiskLimits({})
    assert limits.check_sector_heat([1.0], 1.0).approved is True               # == 2.0
    assert limits.check_sector_heat([1.0], 1.0001).approved is False           # > 2.0


def test_config_overrides_heat_limits() -> None:
    """Explicit config values override the S13 defaults."""
    limits = HLRiskLimits({"max_portfolio_heat_R": 6.0, "max_sector_heat_R": 3.0})
    assert limits._max_portfolio_heat_R == pytest.approx(6.0)
    assert limits._max_sector_heat_R == pytest.approx(3.0)
    # 5R total is now under the raised portfolio limit.
    assert limits.check_portfolio_heat([4.0], 1.0).approved is True


# ---------------------------------------------------------------------------
# Delegation — HLRiskLimits matches a directly-constructed engine
# ---------------------------------------------------------------------------


def test_check_portfolio_heat_delegates() -> None:
    """HLRiskLimits.check_portfolio_heat == PortfolioHeatEngine.check_portfolio_heat."""
    config = {"max_portfolio_heat_R": 4.0, "max_sector_heat_R": 2.0}
    limits = HLRiskLimits(config)
    engine = PortfolioHeatEngine(config)
    for open_r, new_r in ([1.0, 1.0], 1.0), ([2.0, 1.5], 1.0), ([], 0.0):
        via_limits = limits.check_portfolio_heat(open_r, new_r)
        via_engine = engine.check_portfolio_heat(open_r, new_r)
        assert isinstance(via_limits, RiskDecision)
        assert (via_limits.approved, via_limits.reason) == (
            via_engine.approved,
            via_engine.reason,
        )


def test_check_sector_heat_delegates() -> None:
    """HLRiskLimits.check_sector_heat == PortfolioHeatEngine.check_sector_heat."""
    config = {"max_portfolio_heat_R": 4.0, "max_sector_heat_R": 2.0}
    limits = HLRiskLimits(config)
    engine = PortfolioHeatEngine(config)
    for sector_r, new_r in ([1.0], 1.0), ([1.5], 1.0), ([2.0], 0.0):
        via_limits = limits.check_sector_heat(sector_r, new_r)
        via_engine = engine.check_sector_heat(sector_r, new_r)
        assert (via_limits.approved, via_limits.reason) == (
            via_engine.approved,
            via_engine.reason,
        )
