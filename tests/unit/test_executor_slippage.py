"""Unit tests for executor slippage check (AC-04)."""

import pytest
from executor.slippage_check import slippage_reject


class TestSlippageReject:
    """Reject when slippage_pct > max_slippage_pct (e.g. 1%)."""

    def test_within_limit_false(self):
        assert slippage_reject(slippage_pct=0.005, max_slippage_pct=0.01) is False

    def test_at_limit_false(self):
        assert slippage_reject(slippage_pct=0.01, max_slippage_pct=0.01) is False

    def test_exceeds_one_percent_true(self):
        assert slippage_reject(slippage_pct=0.02, max_slippage_pct=0.01) is True

    def test_100_percent_reject(self):
        assert slippage_reject(slippage_pct=0.015, max_slippage_pct=0.01) is True
