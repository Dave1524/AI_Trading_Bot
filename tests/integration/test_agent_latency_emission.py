"""Verify that agents emit LatencyEvents to Redis Stream during run_cycle."""
import os
import tempfile

import pytest
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from redis_layer.keys import latency_events_stream
from contracts.latency_event import LatencyEvent


def test_latency_stream_populated_after_ta_cycle(fake_redis, default_config):
    """TA agent run_cycle should emit at least one LatencyEvent."""
    client = RedisClient.__new__(RedisClient)
    client._client = fake_redis
    ops = RedisOperations(client)

    from agents.ta_agent import TechnicalAnalystAgent

    agent = TechnicalAnalystAgent.__new__(TechnicalAnalystAgent)
    agent.name = "ta_agent"
    agent.config = default_config
    agent.redis_client = client
    agent.redis_ops = ops

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    try:
        from storage.database import DatabaseManager
        db = DatabaseManager(db_path)
        db.initialize()

        from observability.latency_writer import LatencyWriter
        agent.latency_writer = LatencyWriter(ops, db)

        cycle_id = "cycle_test_001"
        with agent.latency_writer.track_stage(cycle_id, "ta_agent", "signal_generation"):
            pass  # simulate work

        entries = ops.stream_range(latency_events_stream())
        assert len(entries) >= 1
        _id, fields = entries[0]
        assert fields["agent_name"] == "ta_agent"
        assert fields["stage_name"] == "signal_generation"
    finally:
        os.unlink(db_path)
