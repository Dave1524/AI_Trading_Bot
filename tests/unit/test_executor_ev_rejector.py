"""Unit tests for ev_rejector — EV-after-costs gate with structured rejection payload."""

import pytest

from executor.ev_rejector import check_ev_after_costs


class TestCheckEvAfterCosts:
    """Pass when ev_after_costs_bps > min_edge_buffer_bps; otherwise rejection payload."""

    @pytest.mark.parametrize(
        "ev_after_costs_bps,min_buffer_bps",
        [
            (10.0, 5.0),       # above buffer
            (5.1, 5.0),        # just above
            (1000.0, 200.0),   # well above
            (0.1, 0.0),        # zero buffer
        ],
    )
    def test_pass_returns_none(self, ev_after_costs_bps: float, min_buffer_bps: float) -> None:
        assert check_ev_after_costs(ev_after_costs_bps, min_buffer_bps) is None

    @pytest.mark.parametrize(
        "ev_after_costs_bps,min_buffer_bps",
        [
            (5.0, 5.0),        # equal (must be strictly greater)
            (4.9, 5.0),        # just below
            (-10.0, 5.0),      # negative
            (0.0, 0.0),        # zero/zero
        ],
    )
    def test_reject_returns_payload(self, ev_after_costs_bps: float, min_buffer_bps: float) -> None:
        result = check_ev_after_costs(ev_after_costs_bps, min_buffer_bps)
        assert result is not None
        reason, extra = result
        assert reason == "ev_below_buffer"
        assert extra == {
            "ev_after_costs_bps": ev_after_costs_bps,
            "min_edge_buffer_bps": min_buffer_bps,
        }

    def test_reject_payload_preserves_input_values_exactly(self) -> None:
        result = check_ev_after_costs(ev_after_costs_bps=2.5, min_buffer_bps=200.0)
        assert result is not None
        reason, extra = result
        assert reason == "ev_below_buffer"
        assert extra["ev_after_costs_bps"] == 2.5
        assert extra["min_edge_buffer_bps"] == 200.0
