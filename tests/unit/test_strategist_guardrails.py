"""Unit tests for strategist.guardrails."""

import pytest
from strategist.guardrails import validate_decisions, IMMUTABLE_PARAMS, ADJUSTABLE_BOUNDS
from strategist.decision_parser import StrategistDecision


class TestValidateDecisions:
    def test_valid_decision_passes(self):
        d = StrategistDecision("risk.min_confidence_threshold", "0.58", "0.62", "test")
        result = validate_decisions([d])
        assert len(result) == 1

    def test_immutable_blocked(self):
        d = StrategistDecision("risk.drawdown_circuit_breaker", "0.05", "0.10", "test")
        result = validate_decisions([d])
        assert len(result) == 0

    def test_all_immutable_params_blocked(self):
        for param in IMMUTABLE_PARAMS:
            d = StrategistDecision(param, "0", "1", "test")
            assert validate_decisions([d]) == []

    def test_llm_spend_caps_immutable(self):
        # Story 226: the per-feature caps map itself is immutable.
        d = StrategistDecision("llm.llm_daily_spend_caps", "1.00", "5.00", "test")
        assert validate_decisions([d]) == []

    def test_llm_spend_caps_sub_path_immutable(self):
        # Story 226: per-feature sub-paths (prefix match) are also blocked.
        d = StrategistDecision(
            "llm.llm_daily_spend_caps.narrative", "1.00", "5.00", "test"
        )
        assert validate_decisions([d]) == []

    def test_out_of_bounds_blocked(self):
        # Min confidence too high
        d = StrategistDecision("risk.min_confidence_threshold", "0.58", "0.90", "test")
        result = validate_decisions([d])
        assert len(result) == 0

    def test_out_of_bounds_low(self):
        d = StrategistDecision("risk.min_confidence_threshold", "0.58", "0.10", "test")
        result = validate_decisions([d])
        assert len(result) == 0

    def test_at_bounds_passes(self):
        lo, hi = ADJUSTABLE_BOUNDS["risk.min_confidence_threshold"]
        d = StrategistDecision("risk.min_confidence_threshold", "0.58", str(lo), "test")
        result = validate_decisions([d])
        assert len(result) == 1

    def test_non_numeric_blocked(self):
        d = StrategistDecision("risk.min_confidence_threshold", "0.58", "abc", "test")
        result = validate_decisions([d])
        assert len(result) == 0

    def test_unknown_param_passes(self):
        # Params not in ADJUSTABLE_BOUNDS or IMMUTABLE are allowed through
        d = StrategistDecision("custom.new_param", "old", "new", "test")
        result = validate_decisions([d])
        assert len(result) == 1

    def test_mixed_decisions(self):
        decisions = [
            StrategistDecision("risk.min_confidence_threshold", "0.58", "0.62", "valid"),
            StrategistDecision("executor.paper_mode", "true", "false", "immutable"),
            StrategistDecision("risk.max_position_pct", "0.003", "0.004", "valid"),
        ]
        result = validate_decisions(decisions)
        assert len(result) == 2
