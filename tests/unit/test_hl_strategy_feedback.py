"""Unit tests for the pure feedback-threshold helper (Story 213 / AGT-03).

Tests the bounds contract of `compute_feedback_threshold`: a single delta nudge,
hard-clamped to `[base, base + cap]`. No Redis, no agents — pure arithmetic.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from config.loader import load_config
from strategy.feedback import (
    FEEDBACK_TTL_SEC,
    FEEDBACK_WINDOW_SEC,
    compute_feedback_threshold,
)


class TestComputeFeedbackThreshold:
    def test_single_delta_within_cap(self):
        """base 0.58 + delta 0.02 (cap 0.10) → 0.60."""
        assert compute_feedback_threshold(0.58, 0.02, 0.10) == pytest.approx(0.60)

    def test_delta_larger_than_cap_clamps_to_base_plus_cap(self):
        """delta 0.50 exceeds cap 0.10 → clamped to base + cap = 0.68."""
        assert compute_feedback_threshold(0.58, 0.50, 0.10) == pytest.approx(0.68)

    def test_result_never_below_base(self):
        """A non-negative delta always raises (or holds) the threshold above base."""
        result = compute_feedback_threshold(0.58, 0.02, 0.10)
        assert result >= 0.58

    def test_zero_delta_returns_base(self):
        """A zero delta is a no-op nudge → exactly base."""
        assert compute_feedback_threshold(0.58, 0.0, 0.10) == pytest.approx(0.58)


class TestFeedbackConstants:
    def test_ttl_matches_acceptance_criteria(self):
        assert FEEDBACK_TTL_SEC == 300

    def test_window_matches_acceptance_criteria(self):
        assert FEEDBACK_WINDOW_SEC == 60


class TestRiskConfigFeedbackFields:
    def test_defaults_yaml_populates_delta_and_cap(self):
        """The two new RiskConfig fields load from defaults.yaml (loader needs no change)."""
        cfg = load_config()
        assert cfg.risk.risk_feedback_threshold_delta == 0.02
        assert cfg.risk.risk_feedback_threshold_cap == 0.10
