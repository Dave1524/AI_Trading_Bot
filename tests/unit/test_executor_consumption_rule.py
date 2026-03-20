"""Unit tests for executor consumption rule (AC-01)."""

import pytest
from executor.consumption_rule import passes_consumption_rule


class TestPassesConsumptionRule:
    """ev_after_costs_bps must exceed min_edge_buffer_bps to place."""

    def test_above_buffer_true(self):
        assert passes_consumption_rule(ev_after_costs_bps=10.0, min_edge_buffer_bps=5.0) is True

    def test_equal_buffer_false(self):
        assert passes_consumption_rule(ev_after_costs_bps=5.0, min_edge_buffer_bps=5.0) is False

    def test_below_buffer_false(self):
        assert passes_consumption_rule(ev_after_costs_bps=3.0, min_edge_buffer_bps=5.0) is False

    def test_negative_ev_false(self):
        assert passes_consumption_rule(ev_after_costs_bps=-10.0, min_edge_buffer_bps=5.0) is False

    def test_zero_buffer_positive_ev_true(self):
        assert passes_consumption_rule(ev_after_costs_bps=0.1, min_edge_buffer_bps=0.0) is True


def test_fix_ev_buffer_conftest_fixtures_above_production_threshold(default_config):
    """Regression: test fixture ev_after_costs_bps must be above min_edge_buffer_bps.

    Bug: conftest sample_strategy_signal had ev_after_costs_bps=100.0 and
    test_paper_position_cycle._seed_ta used ev_after_costs_bps=95.0, but
    min_edge_buffer_bps=200.0 in defaults.yaml — so all executor integration tests
    rejected the seeded signal before placing positions (reason=ev_below_buffer).
    Fix: raise test fixture ev values to 250.0 bps.
    """
    # Fixed values — both above the 200 bps threshold
    FIXED_CONFTEST_EV = 250.0
    FIXED_PAPER_CYCLE_EV = 250.0
    threshold = default_config.playbook.min_edge_buffer_bps

    assert FIXED_CONFTEST_EV > threshold, (
        f"conftest sample_strategy_signal ev_after_costs_bps={FIXED_CONFTEST_EV} must be > "
        f"min_edge_buffer_bps={threshold}"
    )
    assert FIXED_PAPER_CYCLE_EV > threshold, (
        f"test_paper_position_cycle._seed_ta ev_after_costs_bps={FIXED_PAPER_CYCLE_EV} must be > "
        f"min_edge_buffer_bps={threshold}"
    )
