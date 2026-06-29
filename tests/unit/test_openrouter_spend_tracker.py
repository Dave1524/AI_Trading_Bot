"""Unit tests for OpenRouter daily spend tracker (per-feature, Story 226)."""

import pytest

from config.schema import LLMConfig
from openrouter.spend_tracker import DailySpendTracker


def _caps(**overrides: float) -> dict[str, float]:
    """Build a per-feature caps dict, defaulting every spec feature to 1.0."""
    caps = {
        "narrative": 1.0,
        "regime_bias": 1.0,
        "attribution": 1.0,
        "filter": 1.0,
        "default": 1.0,
    }
    caps.update(overrides)
    return caps


class TestDailySpendTracker:
    """Existing behaviour, now feature-scoped (default feature preserves old API)."""

    def test_initial_spend_zero(self):
        cfg = LLMConfig(llm_daily_spend_caps=_caps())
        tracker = DailySpendTracker(cfg)
        assert tracker.get_daily_spend("default") == 0.0
        assert not tracker.is_at_cap("default")
        assert not tracker.would_exceed_cap(0.5, "default")

    def test_add_increments_spend(self):
        cfg = LLMConfig(llm_daily_spend_caps=_caps())
        tracker = DailySpendTracker(cfg)
        tracker.add(0.30, "narrative")
        assert tracker.get_daily_spend("narrative") == 0.30
        tracker.add(0.20, "narrative")
        assert tracker.get_daily_spend("narrative") == 0.50

    def test_is_at_cap_when_reached(self):
        cfg = LLMConfig(llm_daily_spend_caps=_caps(narrative=0.50))
        tracker = DailySpendTracker(cfg)
        tracker.add(0.50, "narrative")
        assert tracker.is_at_cap("narrative")
        assert tracker.would_exceed_cap(0.01, "narrative")

    def test_would_exceed_cap(self):
        cfg = LLMConfig(llm_daily_spend_caps=_caps(narrative=1.0))
        tracker = DailySpendTracker(cfg)
        tracker.add(0.80, "narrative")
        assert not tracker.is_at_cap("narrative")
        assert tracker.would_exceed_cap(0.30, "narrative")
        assert not tracker.would_exceed_cap(0.19, "narrative")

    def test_cap_blocks_additional_spend(self):
        cfg = LLMConfig(llm_daily_spend_caps=_caps(narrative=0.50))
        tracker = DailySpendTracker(cfg)
        tracker.add(0.50, "narrative")
        assert tracker.is_at_cap("narrative")
        # Adding more would exceed cap; the tracker still records it
        # (callers check before add).
        tracker.add(0.10, "narrative")
        assert tracker.get_daily_spend("narrative") == 0.60

    def test_default_feature_arg_preserves_old_api(self):
        # LSP: callers that pass no feature target the "default" bucket.
        cfg = LLMConfig(llm_daily_spend_caps=_caps(default=1.0))
        tracker = DailySpendTracker(cfg)
        tracker.add(0.40)
        assert tracker.get_daily_spend() == 0.40
        assert not tracker.is_at_cap()
        assert tracker.would_exceed_cap(0.70)


class TestPerFeatureAcceptance:
    """Story 226 acceptance: isolation, UTC-midnight reset, unknown->default."""

    def test_budget_isolation_across_features(self):
        cfg = LLMConfig(llm_daily_spend_caps=_caps(narrative=1.0, regime_bias=1.0))
        tracker = DailySpendTracker(cfg)
        tracker.add(0.9, "narrative")

        # Spending on narrative leaves regime_bias untouched.
        assert tracker.budget_remaining("regime_bias") == 1.0
        assert tracker.budget_remaining("narrative") == pytest.approx(0.1)
        assert tracker.is_at_cap("regime_bias") is False
        assert tracker.is_at_cap("narrative") is False

    def test_daily_reset_at_amsterdam_midnight(self, monkeypatch):
        # ADR-006: the spend bucket resets on the Amsterdam trading-day boundary,
        # derived from config.app_timezone.current_trading_day (which spend_tracker
        # imports) — not raw UTC. Mock that seam to advance the day deterministically.
        from datetime import date

        cfg = LLMConfig(llm_daily_spend_caps=_caps(narrative=1.0))
        tracker = DailySpendTracker(cfg)

        today = {"value": date(2026, 6, 4)}
        monkeypatch.setattr(
            "openrouter.spend_tracker.current_trading_day", lambda: today["value"]
        )

        # Day 1: spend accumulates.
        tracker.add(0.75, "narrative")
        assert tracker.get_daily_spend("narrative") == 0.75
        assert tracker.budget_remaining("narrative") == pytest.approx(0.25)

        # Day 2: a new Amsterdam trading day resets the bucket to zero.
        today["value"] = date(2026, 6, 5)
        assert tracker.get_daily_spend("narrative") == 0.0
        assert tracker.budget_remaining("narrative") == 1.0

    def test_unknown_feature_falls_back_to_default_cap(self):
        cfg = LLMConfig(llm_daily_spend_caps=_caps(default=1.0))
        tracker = DailySpendTracker(cfg)

        # Unknown feature uses the "default" cap for its budget math.
        assert tracker.budget_remaining("nope") == 1.0
        assert tracker.is_at_cap("nope") is False

        tracker.add(1.0, "nope")
        assert tracker.is_at_cap("nope") is True
        assert tracker.budget_remaining("nope") == 0.0
