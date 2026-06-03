"""Unit tests for the pure position-size anomaly module (Story 222).

`src/risk/hl_position_anomaly.py` is pure — no Redis, no agent state, no I/O.
It owns two free functions: median_position_size (stats) and is_size_anomalous
(the 3x-median boundary test, window-not-full no-op, degenerate-median guard).
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from risk.hl_position_anomaly import is_size_anomalous, median_position_size


class TestMedianPositionSize:
    def test_odd_length_returns_middle(self):
        assert median_position_size([10.0, 30.0, 20.0]) == 20.0

    def test_even_length_returns_mean_of_middle_two(self):
        # sorted: [10, 20, 30, 40] → mean(20, 30) = 25
        assert median_position_size([40.0, 10.0, 30.0, 20.0]) == 25.0

    def test_single_element_returns_that_element(self):
        assert median_position_size([42.0]) == 42.0

    def test_empty_returns_zero(self):
        assert median_position_size([]) == 0.0


class TestIsSizeAnomalous:
    def _full_window(self, value: float, window: int) -> list[float]:
        return [value] * window

    def test_exactly_three_times_median_is_not_anomalous(self):
        # median 100, multiplier 3 → boundary 300; proposed == 300 must NOT flag.
        sizes = self._full_window(100.0, 50)
        assert is_size_anomalous(300.0, sizes, 3.0, 50) is False

    def test_just_over_three_times_median_is_anomalous(self):
        sizes = self._full_window(100.0, 50)
        assert is_size_anomalous(300.01, sizes, 3.0, 50) is True

    def test_window_not_full_is_noop_even_for_huge_size(self):
        # Only 5 of 50 entries → not full → False regardless of proposed.
        sizes = self._full_window(100.0, 5)
        assert is_size_anomalous(10_000.0, sizes, 3.0, 50) is False

    def test_empty_sizes_is_noop(self):
        assert is_size_anomalous(10_000.0, [], 3.0, 50) is False

    def test_zero_median_does_not_flag(self):
        # Degenerate warmup: a full window of zeros → median 0 → no false reject,
        # no divide-by-zero.
        sizes = self._full_window(0.0, 50)
        assert is_size_anomalous(10_000.0, sizes, 3.0, 50) is False

    def test_negative_median_does_not_flag(self):
        sizes = self._full_window(-100.0, 50)
        assert is_size_anomalous(10_000.0, sizes, 3.0, 50) is False

    def test_full_window_normal_size_is_not_anomalous(self):
        sizes = self._full_window(100.0, 50)
        # proposed below the 3x band → not anomalous.
        assert is_size_anomalous(150.0, sizes, 3.0, 50) is False
