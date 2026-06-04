"""Unit tests for the LLM call-record stream writer (Story 227)."""

from unittest.mock import MagicMock

from redis_layer.keys import system_metrics_llm_calls
from experiments.llm_call_log import record_llm_call


class TestRecordLlmCall:
    def test_writes_one_stream_entry_with_exactly_five_fields(self, redis_ops):
        record_llm_call(
            redis_ops,
            feature="narrative",
            cost_usd=0.0012,
            decision_id="narrative:m1:1717000000000",
            arm="on",
            ts=1717000000.0,
        )

        entries = redis_ops.stream_range(system_metrics_llm_calls())
        assert len(entries) == 1
        _entry_id, fields = entries[0]
        assert set(fields.keys()) == {
            "feature",
            "cost_usd",
            "decision_id",
            "timestamp",
            "experiment_arm",
        }
        assert fields["feature"] == "narrative"
        assert fields["decision_id"] == "narrative:m1:1717000000000"
        assert fields["experiment_arm"] == "on"
        assert float(fields["cost_usd"]) == 0.0012
        assert float(fields["timestamp"]) == 1717000000.0

    def test_redis_failure_is_swallowed(self):
        broken = MagicMock()
        broken.stream_add.side_effect = RuntimeError("redis down")
        # Must not raise — emission is best-effort on the LLM path.
        record_llm_call(
            broken,
            feature="narrative",
            cost_usd=0.0,
            decision_id="narrative:m1:0",
            arm="control",
        )
        broken.stream_add.assert_called_once()
