"""Unit tests for OpenRouter daily spend tracker."""

import pytest

from config.schema import LLMConfig
from openrouter.spend_tracker import DailySpendTracker


class TestDailySpendTracker:
    def test_initial_spend_zero(self):
        cfg = LLMConfig(llm_daily_spend_cap_usd=1.0)
        tracker = DailySpendTracker(cfg)
        assert tracker.get_daily_spend() == 0.0
        assert not tracker.is_at_cap()
        assert not tracker.would_exceed_cap(0.5)

    def test_add_increments_spend(self):
        cfg = LLMConfig(llm_daily_spend_cap_usd=1.0)
        tracker = DailySpendTracker(cfg)
        tracker.add(0.30)
        assert tracker.get_daily_spend() == 0.30
        tracker.add(0.20)
        assert tracker.get_daily_spend() == 0.50

    def test_is_at_cap_when_reached(self):
        cfg = LLMConfig(llm_daily_spend_cap_usd=0.50)
        tracker = DailySpendTracker(cfg)
        tracker.add(0.50)
        assert tracker.is_at_cap()
        assert tracker.would_exceed_cap(0.01)

    def test_would_exceed_cap(self):
        cfg = LLMConfig(llm_daily_spend_cap_usd=1.0)
        tracker = DailySpendTracker(cfg)
        tracker.add(0.80)
        assert not tracker.is_at_cap()
        assert tracker.would_exceed_cap(0.30)
        assert not tracker.would_exceed_cap(0.19)

    def test_cap_blocks_additional_spend(self):
        cfg = LLMConfig(llm_daily_spend_cap_usd=0.50)
        tracker = DailySpendTracker(cfg)
        tracker.add(0.50)
        assert tracker.is_at_cap()
        # Adding more would exceed cap; is_at_cap remains True
        tracker.add(0.10)  # tracker still records it; callers check before add
        assert tracker.get_daily_spend() == 0.60
