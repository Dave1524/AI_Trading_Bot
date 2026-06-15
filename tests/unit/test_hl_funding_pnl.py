"""Tests for HL funding P&L calculation.

funding_rate in features is the per-8h rate (per SPEC-009 S5.1 and domain/events.py).
Formula: funding_usd = side_sign × size × entry_px × (rate / 8) × (hold_sec / 3600)
Sign: LONG pays when rate > 0 (side_sign=-1); SHORT receives (side_sign=+1).

Gate: make test-hl + make lint.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import compute_paper_funding_usd


class TestComputePaperFundingUsd:
    """Pure function: sign correctness, proration, fail-open edge cases."""

    # --- sign correctness ---

    def test_long_pays_when_rate_positive(self):
        # LONG + positive rate → funding_usd < 0 (a cost)
        result = compute_paper_funding_usd(
            side_raw="LONG",
            size=1.0,
            entry_px=50_000.0,
            funding_rate=0.0001,  # 0.01% per 8h
            hold_seconds=3600.0,  # 1 hour
        )
        assert result < 0

    def test_short_receives_when_rate_positive(self):
        # SHORT + positive rate → funding_usd > 0 (a credit)
        result = compute_paper_funding_usd(
            side_raw="SHORT",
            size=1.0,
            entry_px=50_000.0,
            funding_rate=0.0001,
            hold_seconds=3600.0,
        )
        assert result > 0

    def test_long_receives_when_rate_negative(self):
        # LONG + negative rate → funding_usd > 0 (a credit)
        result = compute_paper_funding_usd(
            side_raw="LONG",
            size=1.0,
            entry_px=50_000.0,
            funding_rate=-0.0001,
            hold_seconds=3600.0,
        )
        assert result > 0

    def test_short_pays_when_rate_negative(self):
        # SHORT + negative rate → funding_usd < 0 (a cost)
        result = compute_paper_funding_usd(
            side_raw="SHORT",
            size=1.0,
            entry_px=50_000.0,
            funding_rate=-0.0001,
            hold_seconds=3600.0,
        )
        assert result < 0

    def test_long_and_short_symmetric(self):
        # LONG and SHORT should produce equal-magnitude, opposite-sign funding
        f_long = compute_paper_funding_usd("LONG", 1.0, 50_000.0, 0.0001, 3600.0)
        f_short = compute_paper_funding_usd("SHORT", 1.0, 50_000.0, 0.0001, 3600.0)
        assert abs(f_long + f_short) < 1e-10  # sum ≈ 0

    # --- zero cases ---

    def test_zero_rate_returns_zero(self):
        result = compute_paper_funding_usd("LONG", 1.0, 50_000.0, 0.0, 3600.0)
        assert result == pytest.approx(0.0)

    def test_zero_hold_returns_zero(self):
        result = compute_paper_funding_usd("LONG", 1.0, 50_000.0, 0.0001, 0.0)
        assert result == pytest.approx(0.0)

    def test_none_rate_returns_zero(self):
        result = compute_paper_funding_usd("LONG", 1.0, 50_000.0, None, 3600.0)
        assert result == pytest.approx(0.0)

    # --- proration ---

    def test_proration_double_hold_doubles_funding(self):
        f1h = compute_paper_funding_usd("SHORT", 1.0, 50_000.0, 0.0001, 3600.0)
        f2h = compute_paper_funding_usd("SHORT", 1.0, 50_000.0, 0.0001, 7200.0)
        assert f2h == pytest.approx(2.0 * f1h)

    def test_proration_8h_full_period(self):
        # After one 8h period: long pays rate × notional
        # rate=0.0001 per 8h, notional=$50_000, hold=8h
        # expected = -1 × 50_000 × 0.0001 = -$5.00
        result = compute_paper_funding_usd("LONG", 1.0, 50_000.0, 0.0001, 8 * 3600.0)
        assert result == pytest.approx(-5.0, rel=1e-6)

    def test_proration_size_scales_proportionally(self):
        f1 = compute_paper_funding_usd("SHORT", 1.0, 50_000.0, 0.0001, 3600.0)
        f2 = compute_paper_funding_usd("SHORT", 2.0, 50_000.0, 0.0001, 3600.0)
        assert f2 == pytest.approx(2.0 * f1)

    # --- side alias coverage ---

    def test_sell_alias_treated_as_short(self):
        f_short = compute_paper_funding_usd("SHORT", 1.0, 50_000.0, 0.0001, 3600.0)
        f_sell = compute_paper_funding_usd("SELL", 1.0, 50_000.0, 0.0001, 3600.0)
        assert f_short == pytest.approx(f_sell)

    def test_buy_alias_treated_as_long(self):
        f_long = compute_paper_funding_usd("LONG", 1.0, 50_000.0, 0.0001, 3600.0)
        f_buy = compute_paper_funding_usd("BUY", 1.0, 50_000.0, 0.0001, 3600.0)
        assert f_long == pytest.approx(f_buy)


class TestNetPnlFormula:
    """net_pnl = gross - fee + funding holds end-to-end."""

    def test_net_includes_funding_cost(self):
        # For a LONG trade with positive rate: funding is a cost → net < gross - fee
        gross = 100.0
        fee = 5.0
        funding = compute_paper_funding_usd("LONG", 1.0, 50_000.0, 0.0001, 3600.0)
        net = gross - fee + funding
        assert net < gross - fee  # funding reduces net for LONG paying

    def test_net_includes_funding_credit(self):
        # For a SHORT trade with positive rate: funding is a credit → net > gross - fee
        gross = 100.0
        fee = 5.0
        funding = compute_paper_funding_usd("SHORT", 1.0, 50_000.0, 0.0001, 3600.0)
        net = gross - fee + funding
        assert net > gross - fee  # funding increases net for SHORT receiving
