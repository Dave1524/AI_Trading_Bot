"""Unit tests for CycleLatencyRecorder concern."""

from __future__ import annotations

import logging
import time

import pytest

from agents.concerns.cycle_latency import CycleLatencyRecorder
from redis_layer.keys import metrics_latency_cycle


class TestRecord:
    def test_writes_elapsed_ms_to_sorted_set(self, redis_ops):
        recorder = CycleLatencyRecorder(redis_ops, "test_agent", sla_ms=500)
        cycle_start = time.time() - 0.1
        recorder.record(cycle_start)
        members = redis_ops.sorted_set_rev_range_by_rank(
            metrics_latency_cycle(), 0, 10
        )
        assert members, "expected at least one member"
        elapsed = int(members[0])
        assert elapsed >= 95

    def test_trims_to_1000_entries(self, redis_ops):
        # Pre-fill the sorted set with 1100 distinct members.
        for i in range(1100):
            redis_ops.sorted_set_add(metrics_latency_cycle(), {f"v{i}": float(i)})
        recorder = CycleLatencyRecorder(redis_ops, "test_agent", sla_ms=500)
        recorder.record(time.time())
        count = redis_ops._r.zcard(metrics_latency_cycle())
        assert count <= 1000

    def test_over_sla_logs_warning(self, redis_ops, caplog):
        recorder = CycleLatencyRecorder(redis_ops, "executor", sla_ms=100)
        with caplog.at_level(logging.WARNING):
            recorder.record(time.time() - 0.5)
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        msgs = [r.getMessage() for r in warnings]
        assert any("sla_breach" in m and "executor" in m for m in msgs)

    def test_under_sla_no_warning(self, redis_ops, caplog):
        recorder = CycleLatencyRecorder(redis_ops, "ta", sla_ms=500)
        with caplog.at_level(logging.WARNING):
            recorder.record(time.time())
        assert not any(
            "sla_breach" in r.getMessage() for r in caplog.records
        )

    def test_tolerates_redis_failure(self, redis_ops, caplog):
        def boom(*args, **kwargs):
            raise RuntimeError("redis down")

        redis_ops.sorted_set_add = boom  # type: ignore[method-assign]
        recorder = CycleLatencyRecorder(redis_ops, "test", sla_ms=500)
        with caplog.at_level(logging.WARNING):
            recorder.record(time.time())
