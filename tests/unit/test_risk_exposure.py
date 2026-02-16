"""Unit tests for risk exposure (10% cap, decay)."""

import pytest

from risk.exposure import OpenPosition, decayed_exposure, exposure_exceeded, total_exposure_pct


class TestDecayedExposure:
    def test_elapsed_beyond_horizon_returns_zero(self):
        pos = OpenPosition(size_pct=0.05, timestamp_placed=100.0, time_horizon_sec=60)
        assert decayed_exposure(pos, now_ts=200.0) == 0.0

    def test_just_placed_returns_full(self):
        pos = OpenPosition(size_pct=0.05, timestamp_placed=100.0, time_horizon_sec=60)
        assert decayed_exposure(pos, now_ts=100.0) == pytest.approx(0.05)

    def test_half_elapsed_returns_half(self):
        pos = OpenPosition(size_pct=0.10, timestamp_placed=0.0, time_horizon_sec=100)
        assert decayed_exposure(pos, now_ts=50.0) == pytest.approx(0.05)


class TestTotalExposurePct:
    def test_empty_returns_zero(self):
        assert total_exposure_pct([], now_ts=100.0) == 0.0

    def test_sum_decayed(self):
        positions = [
            OpenPosition(size_pct=0.05, timestamp_placed=0.0, time_horizon_sec=100),
            OpenPosition(size_pct=0.03, timestamp_placed=0.0, time_horizon_sec=100),
        ]
        assert total_exposure_pct(positions, now_ts=0.0) == pytest.approx(0.08)


class TestExposureExceeded:
    def test_within_limit_returns_false(self):
        positions = [OpenPosition(size_pct=0.05, timestamp_placed=0.0, time_horizon_sec=100)]
        assert exposure_exceeded(positions, proposed_size_pct=0.03, now_ts=0.0, max_exposure_pct=0.10) is False

    def test_exceeds_limit_returns_true(self):
        positions = [OpenPosition(size_pct=0.08, timestamp_placed=0.0, time_horizon_sec=100)]
        assert exposure_exceeded(positions, proposed_size_pct=0.05, now_ts=0.0, max_exposure_pct=0.10) is True
