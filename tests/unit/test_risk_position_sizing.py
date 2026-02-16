"""Unit tests for risk position sizing (Kelly + caps)."""

import pytest

from risk.position_sizing import cap_position_pct, kelly_fraction


class TestKellyFraction:
    def test_kelly_zero_prob_returns_zero(self):
        assert kelly_fraction(0.0) == 0.0

    def test_kelly_one_prob_returns_zero(self):
        assert kelly_fraction(1.0) == 0.0

    def test_kelly_50_prob_returns_small_fraction(self):
        f = kelly_fraction(0.5)
        assert 0 <= f <= 1

    def test_kelly_60_prob_returns_positive(self):
        f = kelly_fraction(0.6, odds_payout=0.9)
        assert f > 0
        assert f <= 1

    def test_kelly_40_prob_returns_zero(self):
        f = kelly_fraction(0.4, odds_payout=0.9)
        assert f == 0.0

    def test_kelly_clamped_to_one(self):
        f = kelly_fraction(0.95, odds_payout=2.0)
        assert f <= 1.0


class TestCapPositionPct:
    def test_proposed_within_caps_returns_ok(self):
        pct, reason = cap_position_pct(
            proposed_size_pct=0.003,
            capital_usd=10000.0,
            available_liquidity_usd=50000.0,
            max_position_pct_hard_cap=0.005,
            max_position_pct_of_liquidity=0.01,
        )
        assert pct == 0.003
        assert reason == "ok"

    def test_proposed_exceeds_hard_cap_returns_size_cap(self):
        pct, reason = cap_position_pct(
            proposed_size_pct=0.01,
            capital_usd=10000.0,
            available_liquidity_usd=100000.0,
            max_position_pct_hard_cap=0.005,
            max_position_pct_of_liquidity=0.01,
        )
        assert pct == 0.005
        assert reason == "size_cap"

    def test_proposed_exceeds_liquidity_cap_returns_size_cap(self):
        # 1% of 10000 = 100 USD; 0.5% of 10000 capital = 50 USD
        # Effective cap = min(0.005, 100/10000) = min(0.005, 0.01) = 0.005
        pct, reason = cap_position_pct(
            proposed_size_pct=0.008,
            capital_usd=10000.0,
            available_liquidity_usd=10000.0,
            max_position_pct_hard_cap=0.005,
            max_position_pct_of_liquidity=0.01,
        )
        assert pct == 0.005
        assert reason == "size_cap"

    def test_zero_capital_uses_hard_cap_only(self):
        pct, reason = cap_position_pct(
            proposed_size_pct=0.01,
            capital_usd=0.0,
            available_liquidity_usd=50000.0,
            max_position_pct_hard_cap=0.005,
            max_position_pct_of_liquidity=0.01,
        )
        assert pct == 0.005
        assert reason == "size_cap"
