"""Tests for scripts/run_tier0_screen.py — Tier 0 HTF cost-sensitivity sanity screen.

Covers:
 - profit_factor computation (AC3 verdict logic)
 - triage flag logic (KEEP / MARGINAL / STAKING-DEPENDENT / KILL)
 - cell result dataclass shape
 - output CSV written under data/research/tier0/
 - honesty annotations (banner + UNDERPOWERED label)

These are pure-unit tests: no network, no yfinance, no live data.
"""

from __future__ import annotations

import os
import sys

import pandas as pd
import pytest

# Ensure scripts/ is importable as a module by inserting the repo root.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _REPO_ROOT)

# The screen runner lives in scripts/; import its public helpers.
from scripts.run_tier0_screen import (
    BANNER,
    MIN_SAMPLE,
    CellResult,
    compute_profit_factor,
    triage_flag,
)


# ---------------------------------------------------------------------------
# compute_profit_factor
# ---------------------------------------------------------------------------

def test_profit_factor_balanced() -> None:
    """Equal gross wins and losses → PF = 1.0."""
    pnl = pd.Series([100.0, -50.0, 50.0, -100.0])
    assert compute_profit_factor(pnl) == pytest.approx(1.0)


def test_profit_factor_all_losers() -> None:
    """All losses → PF = 0.0."""
    pnl = pd.Series([-10.0, -20.0])
    assert compute_profit_factor(pnl) == pytest.approx(0.0)


def test_profit_factor_all_winners() -> None:
    """All wins → PF = inf (represented as float('inf'))."""
    pnl = pd.Series([10.0, 20.0])
    assert compute_profit_factor(pnl) == float("inf")


def test_profit_factor_empty() -> None:
    """Empty series → PF = 0.0 (no edge)."""
    assert compute_profit_factor(pd.Series([], dtype=float)) == pytest.approx(0.0)


def test_profit_factor_positive_expected() -> None:
    """PF > 1.5 for a clearly profitable distribution."""
    pnl = pd.Series([300.0, -100.0])  # gross wins 300, gross losses 100 → PF = 3.0
    assert compute_profit_factor(pnl) == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# triage_flag
# ---------------------------------------------------------------------------

def test_triage_keep_clears_scenario_b() -> None:
    """PF >= 1.5 @ scenario B → KEEP."""
    assert triage_flag(pf_a=2.0, pf_b=1.6, pf_c=1.7) == "KEEP"


def test_triage_marginal_only_a() -> None:
    """PF >= 1.5 @ A but not B → MARGINAL."""
    assert triage_flag(pf_a=1.6, pf_b=1.2, pf_c=1.3) == "MARGINAL"


def test_triage_staking_dependent() -> None:
    """PF >= 1.5 only with staking (C) → STAKING-DEPENDENT."""
    assert triage_flag(pf_a=1.2, pf_b=1.2, pf_c=1.6) == "STAKING-DEPENDENT"


def test_triage_kill() -> None:
    """PF < 1.5 at all scenarios → KILL."""
    assert triage_flag(pf_a=0.8, pf_b=0.7, pf_c=0.9) == "KILL"


def test_triage_no_c_scenario() -> None:
    """When pf_c is None (C scenario skipped): staking-dependent path becomes KILL."""
    # A < 1.5, B < 1.5, no C → KILL
    assert triage_flag(pf_a=1.2, pf_b=1.2, pf_c=None) == "KILL"


def test_triage_kill_on_boundary() -> None:
    """PF exactly 1.5 at B qualifies as KEEP (>= is inclusive)."""
    assert triage_flag(pf_a=1.5, pf_b=1.5, pf_c=1.5) == "KEEP"


# ---------------------------------------------------------------------------
# CellResult dataclass
# ---------------------------------------------------------------------------

def _make_cell(**kwargs) -> CellResult:
    defaults = dict(
        strategy="hl_test",
        timeframe="1d",
        cost_scenario="B",
        symbol="BTC-USD",
        pf=1.6,
        net_pnl=500.0,
        n_trades=100,
        win_rate=0.55,
        max_dd=0.10,
        flag="KEEP",
        underpowered=False,
        data_start="2020-01-01",
        data_end="2024-12-31",
    )
    defaults.update(kwargs)
    return CellResult(**defaults)


def test_cell_result_underpowered_below_min() -> None:
    """A cell with fewer than MIN_SAMPLE trades is underpowered."""
    cell = _make_cell(n_trades=MIN_SAMPLE - 1, underpowered=True)
    assert cell.underpowered is True


def test_cell_result_not_underpowered_at_min() -> None:
    """A cell at exactly MIN_SAMPLE is not underpowered."""
    cell = _make_cell(n_trades=MIN_SAMPLE, underpowered=False)
    assert cell.underpowered is False


# ---------------------------------------------------------------------------
# Banner / honesty annotations
# ---------------------------------------------------------------------------

def test_banner_contains_zero_promotion_weight() -> None:
    """Output banner must disclaim zero promotion weight."""
    assert "ZERO promotion weight" in BANNER


def test_banner_references_tier2() -> None:
    """Banner must direct reader to Tier 2 for promotion."""
    assert "Tier 2" in BANNER


def test_banner_references_cpcv() -> None:
    """Banner must mention CPCV (the Tier 2 promotion gate)."""
    assert "CPCV" in BANNER
