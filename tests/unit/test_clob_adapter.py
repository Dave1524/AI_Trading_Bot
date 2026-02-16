"""Unit tests for CLOB adapter: paper (no network), mock (configurable)."""

import pytest
from executor.clob_adapter import (
    PaperClobAdapter,
    MockClobAdapter,
    PlaceResult,
)


class TestPaperClobAdapter:
    """Paper mode: log intent only; no real submit."""

    def test_place_order_returns_success(self):
        adapter = PaperClobAdapter()
        result = adapter.place_order("m1", "YES", 0.003, "MAKER_LIMIT")
        assert result.success is True
        assert result.order_id is not None
        assert "paper-" in result.order_id
        assert "m1" in result.order_id
        assert result.error_message is None

    def test_place_order_idempotent_keys_different(self):
        adapter = PaperClobAdapter()
        r1 = adapter.place_order("m1", "YES", 0.003, "MAKER_LIMIT")
        r2 = adapter.place_order("m1", "YES", 0.003, "MAKER_LIMIT")
        assert r1.order_id != r2.order_id


class TestMockClobAdapter:
    """Mock for tests: configurable success/failure and slippage reject."""

    def test_success_by_default(self):
        adapter = MockClobAdapter()
        result = adapter.place_order("m1", "YES", 0.003, "MAKER_LIMIT")
        assert result.success is True
        assert result.order_id is not None

    def test_failure_when_configured(self):
        adapter = MockClobAdapter(success=False)
        result = adapter.place_order("m1", "YES", 0.003, "MAKER_LIMIT")
        assert result.success is False
        assert result.error_message == "mock failure"

    def test_slippage_reject_when_exceeds_max(self):
        adapter = MockClobAdapter(
            success=True,
            reject_slippage=True,
            slippage_pct=0.02,
            max_slippage_pct=0.01,
        )
        result = adapter.place_order("m1", "YES", 0.003, "MAKER_LIMIT")
        assert result.success is False
        assert "slippage" in (result.error_message or "").lower()

    def test_slippage_within_limit_succeeds(self):
        adapter = MockClobAdapter(
            success=True,
            reject_slippage=True,
            slippage_pct=0.005,
            max_slippage_pct=0.01,
        )
        result = adapter.place_order("m1", "YES", 0.003, "MAKER_LIMIT")
        assert result.success is True
