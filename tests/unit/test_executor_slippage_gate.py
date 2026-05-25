"""Unit tests for slippage_gate — slippage gate with structured rejection payload."""

import pytest

from executor.slippage_gate import check_slippage


class TestCheckSlippage:
    """Pass when slippage_pct <= max_slippage_pct; otherwise rejection payload."""

    @pytest.mark.parametrize(
        "slippage_pct,max_slippage_pct",
        [
            (0.005, 0.01),     # well below limit
            (0.01, 0.01),      # at the limit (inclusive)
            (0.0, 0.01),       # zero slippage
            (0.0, 0.0),        # zero/zero
        ],
    )
    def test_pass_returns_none(self, slippage_pct: float, max_slippage_pct: float) -> None:
        assert check_slippage(slippage_pct, max_slippage_pct) is None

    @pytest.mark.parametrize(
        "slippage_pct,max_slippage_pct",
        [
            (0.011, 0.01),     # just above
            (0.02, 0.01),      # 2x limit
            (0.5, 0.01),       # far above
            (0.001, 0.0),      # any positive vs zero
        ],
    )
    def test_reject_returns_payload(self, slippage_pct: float, max_slippage_pct: float) -> None:
        result = check_slippage(slippage_pct, max_slippage_pct)
        assert result is not None
        reason, extra = result
        assert reason == "slippage_reject"
        assert extra == {
            "estimated_slippage_pct": slippage_pct,
            "max_slippage_pct": max_slippage_pct,
        }

    def test_reject_payload_preserves_input_values_exactly(self) -> None:
        result = check_slippage(slippage_pct=0.025, max_slippage_pct=0.01)
        assert result is not None
        reason, extra = result
        assert reason == "slippage_reject"
        assert extra["estimated_slippage_pct"] == 0.025
        assert extra["max_slippage_pct"] == 0.01
