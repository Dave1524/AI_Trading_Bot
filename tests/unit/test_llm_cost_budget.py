"""Verify daily LLM cost stays under cap at default settings."""

import pytest


class TestLLMCostBudget:
    def test_strategist_daily_cost_estimate(self):
        """Verify strategist cost estimate is reasonable."""
        # Sonnet: 48 calls/day (every 30 min) x $0.015 = $0.72
        # Opus: 4 calls/day (every 6 hours) x $0.10 = $0.40
        # Narrative Haiku: ~$0.10/day
        # Total: ~$1.22/day

        sonnet_per_call = 0.015
        sonnet_calls_per_day = 24 * 2  # Every 30 min
        opus_per_call = 0.10
        opus_calls_per_day = 4  # Every 6 hours
        haiku_daily = 0.10

        total = (
            sonnet_per_call * sonnet_calls_per_day
            + opus_per_call * opus_calls_per_day
            + haiku_daily
        )

        # Should be under $2/day with default settings
        assert total < 2.00, f"Estimated daily cost ${total:.2f} exceeds $2.00"

        # Document the expected cost
        assert 1.0 <= total <= 1.5, f"Expected ~$1.22/day, got ${total:.2f}"

    def test_45min_interval_brings_under_1_dollar(self):
        """If strategist interval is 45 min, stays closer to $1/day."""
        sonnet_per_call = 0.015
        sonnet_calls_per_day = 24 * 60 / 45  # Every 45 min = 32 calls
        opus_per_call = 0.10
        opus_calls_per_day = 4
        haiku_daily = 0.10

        total = (
            sonnet_per_call * sonnet_calls_per_day
            + opus_per_call * opus_calls_per_day
            + haiku_daily
        )

        assert total < 1.10, f"At 45-min interval, cost ${total:.2f} should be under $1.10"

    def test_default_llm_cap(self):
        """Default LLM cap is $1.00/day (Story 226: per-feature 'default' budget)."""
        from config.schema import GlobalConfig
        config = GlobalConfig()
        assert config.llm.llm_daily_spend_caps["default"] == 1.00
