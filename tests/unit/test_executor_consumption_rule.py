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
