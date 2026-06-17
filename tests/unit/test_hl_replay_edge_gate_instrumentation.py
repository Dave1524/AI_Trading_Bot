"""Phase 1 (HL structural-R) — replay_edge_gate instrumentation extensions.

Adds, per realized fill: ``captured_bps`` (realized fill->exit move) and a
structural-vs-arithmetic target-distance helper. Pure row-dict functions, tested
without a database (mirrors the existing replay pure-core tests).
"""

from __future__ import annotations

import pytest

from scripts.replay_edge_gate import (
    arithmetic_target_bps,
    captured_bps,
    structural_target_distance_bps,
)


class TestCapturedBps:
    def test_long_capture_positive(self):
        # entry 100 -> exit 101 = +100 bps captured.
        row = {"fill_px": 100.0, "exit_px": 101.0, "side": "LONG"}
        assert captured_bps(row) == pytest.approx(100.0)

    def test_long_capture_negative_on_loss(self):
        row = {"fill_px": 100.0, "exit_px": 99.0, "side": "LONG"}
        assert captured_bps(row) == pytest.approx(-100.0)

    def test_short_capture_positive_when_price_drops(self):
        # SHORT entry 100 -> exit 99 = +100 bps captured (favorable).
        row = {"fill_px": 100.0, "exit_px": 99.0, "side": "SHORT"}
        assert captured_bps(row) == pytest.approx(100.0)

    def test_unmeasurable_returns_none(self):
        assert captured_bps({"fill_px": None, "exit_px": 101.0}) is None
        assert captured_bps({"fill_px": 100.0, "exit_px": None}) is None
        assert captured_bps({"fill_px": 0.0, "exit_px": 101.0}) is None


class TestArithmeticTargetBps:
    def test_arithmetic_target_from_rr(self):
        # stop 50 bps away, min_r 1.5 -> arithmetic target = 75 bps.
        row = {"fill_px": 100.0, "stop_loss_px": 99.5, "side": "LONG"}
        assert arithmetic_target_bps(row, min_r=1.5) == pytest.approx(75.0)

    def test_unmeasurable_returns_none(self):
        assert arithmetic_target_bps({"fill_px": 100.0, "stop_loss_px": None}) is None


class TestStructuralVsArithmeticDistance:
    def test_structural_closer_than_arithmetic_is_negative(self):
        # realized target (target_px) 40 bps out; arithmetic (1.5R off a 50bps stop)
        # = 75 bps. structural - arithmetic = -35 bps (structure is closer/reachable).
        row = {"fill_px": 100.0, "stop_loss_px": 99.5, "target_px": 100.4, "side": "LONG"}
        d = structural_target_distance_bps(row, min_r=1.5)
        assert d == pytest.approx(40.0 - 75.0)

    def test_unmeasurable_returns_none(self):
        assert structural_target_distance_bps({"fill_px": 100.0, "stop_loss_px": 99.5}) is None
