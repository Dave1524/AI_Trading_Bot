"""C1 — fee-floor roster-admission guard (Net-Edge Reset, 2026-07-31).

Why this test exists
---------------------
A 1-minute clock's honest ~12 bps round-trip cost is ~0.6R of the risk unit —
arithmetic, not tuning. hl_trend_continuation (PAUSED 2026-06-20) and
hl_mean_reversion (SUSPENDED 2026-07-14) were already suspended operationally;
this file makes the exclusion STRUCTURAL: a parametrized regression, derived at
COLLECTION TIME from the real ``DEFAULT_HL_STRATEGY_CONFIG`` /
``DEFAULT_HL_RISK_CONFIG`` dicts (not a fixture, not a hardcoded setup_id
list), so a strategy added to either ``strategies_enabled`` or any
``allocator_regime_rules`` list is covered automatically — zero test edits.

Self-contained: pure calls against ``strategy.fee_floor`` + the real config
dicts. No Redis, no SQLite, no network.
"""

from __future__ import annotations

import pytest

# Import side effect: registers every bundled strategy plugin (populates
# strategy.registry._REGISTRY) — see strategy/plugins/__init__.py docstring.
# Required so registry.get_meta(setup_id) resolves for every roster member,
# regardless of what other test modules pytest has already collected.
import strategy.plugins  # noqa: F401
from risk.hl_default_risk_config import DEFAULT_HL_RISK_CONFIG
from strategy.fee_floor import (
    FeeFloorNotConfiguredError,
    fee_floor_violations,
    roster_setup_ids,
    stop_floor_bps,
)
from strategy.hl_default_strategy_config import DEFAULT_HL_STRATEGY_CONFIG
from strategy.plugins.funding_carry import SETUP_ID as FUNDING_CARRY_SETUP_ID
from strategy.registry import get_meta

# Parametrized at COLLECTION TIME from the real config dicts — this is what
# makes "any new roster strategy is automatically covered" actually true.
ROSTER_SETUP_IDS = roster_setup_ids(DEFAULT_HL_STRATEGY_CONFIG, DEFAULT_HL_RISK_CONFIG)


@pytest.mark.parametrize("setup_id", ROSTER_SETUP_IDS)
def test_roster_strategy_clears_fee_floor(setup_id: str) -> None:
    """Every live roster strategy's stop floor must clear fee_floor_stop_mult x cost."""
    meta = get_meta(setup_id)
    floor_bps = stop_floor_bps(meta.bar_interval, DEFAULT_HL_RISK_CONFIG)
    required_bps = (
        DEFAULT_HL_RISK_CONFIG["fee_floor_stop_mult"]
        * DEFAULT_HL_RISK_CONFIG["edge_vs_cost_round_trip_bps"]
    )
    assert floor_bps >= required_bps, (
        f"{setup_id} ({meta.bar_interval}) stop floor {floor_bps:.1f} bps < "
        f"required {required_bps:.1f} bps"
    )


def test_no_1m_strategy_in_roster() -> None:
    """No roster setup_id may declare bar_interval=='1m' (the C1 retirement contract)."""
    assert ROSTER_SETUP_IDS, "roster is empty; this assertion would be vacuous"
    for setup_id in ROSTER_SETUP_IDS:
        meta = get_meta(setup_id)
        assert meta.bar_interval != "1m", (
            f"{setup_id} is a 1m strategy and must not be in the live roster"
        )


def test_guard_catches_sub_floor_strategy() -> None:
    """Prove the guard guards: a synthetic 1m roster must report exactly one violation.

    Uses hl_funding_carry — already registered (bar_interval='1m') and dormant
    (not in strategies_enabled / allocator_regime_rules) — named in a
    SYNTHETIC strategy_config. Never mutates global registry state.
    """
    synthetic_strategy_config = {"strategies_enabled": [FUNDING_CARRY_SETUP_ID]}
    violations = fee_floor_violations(synthetic_strategy_config, DEFAULT_HL_RISK_CONFIG)

    assert len(violations) == 1
    setup_id, bar_interval, floor_bps, required_bps = violations[0]
    assert setup_id == FUNDING_CARRY_SETUP_ID
    assert bar_interval == "1m"
    assert floor_bps == pytest.approx(36.0)  # 3.0 x 12 bps min_stop_cost_mult floor
    assert required_bps == pytest.approx(60.0)  # 5.0 x 12 bps fee_floor_stop_mult


def test_fee_in_r_arithmetic() -> None:
    """fee-in-R at the 1d floor must be <= 1 / fee_floor_stop_mult (0.20 at 5.0x)."""
    floor_bps = stop_floor_bps("1d", DEFAULT_HL_RISK_CONFIG)
    round_trip_bps = DEFAULT_HL_RISK_CONFIG["edge_vs_cost_round_trip_bps"]
    assert round_trip_bps / floor_bps <= 0.20


def test_fee_floor_stop_mult_is_live_not_decorative() -> None:
    """Bumping fee_floor_stop_mult must flip the whole current roster to violating.

    Pins that the knob is actually READ from config, not hardcoded: a copied
    dict at 10.0x makes even the 1d roster (currently 8.3x the cost) fail.
    """
    bumped_risk_config = {**DEFAULT_HL_RISK_CONFIG, "fee_floor_stop_mult": 10.0}
    violations = fee_floor_violations(DEFAULT_HL_STRATEGY_CONFIG, bumped_risk_config)
    assert {v[0] for v in violations} == set(ROSTER_SETUP_IDS)


def test_guard_fails_closed_when_the_knob_is_absent() -> None:
    """A risk config without fee_floor_stop_mult must RAISE, never report "clean".

    The knob used to default to 0.0, making required_bps zero so every roster
    strategy passed trivially. A guard that cannot evaluate its input must be
    loud, not green — an empty violations list has to mean "checked and clean".
    """
    unconfigured = {k: v for k, v in DEFAULT_HL_RISK_CONFIG.items() if k != "fee_floor_stop_mult"}

    with pytest.raises(FeeFloorNotConfiguredError):
        fee_floor_violations(DEFAULT_HL_STRATEGY_CONFIG, unconfigured)
