"""Unit tests for HLStopHitMonitor — anomalous stop-hit circuit breaker (SPEC-009 S9.3)."""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import risk.hl_stop_hit_monitor as mod
from risk.hl_stop_hit_monitor import HLStopHitMonitor


def _monitor(max_hits: int = 5, window: float = 300.0) -> HLStopHitMonitor:
    return HLStopHitMonitor(
        MagicMock(),
        {"max_consecutive_stop_hits": max_hits, "stop_hit_window_sec": window},
    )


class TestHLStopHitMonitor:
    def test_records_hit_and_returns_false_below_threshold(self):
        mon = _monitor(max_hits=5)
        assert [mon.record_stop_hit("BTC") for _ in range(4)] == [False] * 4

    def test_returns_true_at_threshold(self):
        mon = _monitor(max_hits=5)
        for _ in range(4):
            assert mon.record_stop_hit("BTC") is False
        assert mon.record_stop_hit("BTC") is True

    def test_hits_outside_window_ignored(self, monkeypatch):
        # 4 hits at t=1000 then 1 hit at t=1301 (window=300) -> only the last is
        # in-window. Without eviction 5 hits would trip (max=5); eviction -> 1 -> False.
        mon = _monitor(max_hits=5, window=300.0)
        clock = {"t": 1000.0}
        monkeypatch.setattr(mod.time, "time", lambda: clock["t"])
        for _ in range(4):
            mon.record_stop_hit("BTC")
        clock["t"] = 1000.0 + 301.0
        assert mon.record_stop_hit("BTC") is False

    def test_per_symbol_windows_isolated(self):
        mon = _monitor(max_hits=2)
        assert mon.record_stop_hit("BTC") is False
        assert mon.record_stop_hit("ETH") is False  # ETH window independent of BTC
        assert mon.record_stop_hit("BTC") is True

    def test_fail_safe_on_redis_error(self):
        # Even at threshold, an observability-write Redis error must NOT escalate:
        # record_stop_hit swallows it and returns False (never raises).
        ops = MagicMock()
        ops.hash_set.side_effect = RuntimeError("redis down")
        mon = HLStopHitMonitor(ops, {"max_consecutive_stop_hits": 1})
        assert mon.record_stop_hit("BTC") is False

    def test_publishes_window_count_to_monitoring_hash(self):
        ops = MagicMock()
        mon = HLStopHitMonitor(ops, {"max_consecutive_stop_hits": 5})
        mon.record_stop_hit("BTC")
        assert ops.hash_set.called


def test_track_boundary_no_contracts_in_stop_hit_monitor():
    root = Path(__file__).resolve().parents[2] / "src" / "risk" / "hl_stop_hit_monitor.py"
    tree = ast.parse(root.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] == "contracts":
                pytest.fail("hl_stop_hit_monitor imports contracts")
