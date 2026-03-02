import os
import tempfile
import time

import pytest
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage.database import DatabaseManager
from observability.latency_writer import LatencyWriter
from contracts.latency_event import LatencyEvent


@pytest.fixture
def writer(fake_redis):
    client = RedisClient.__new__(RedisClient)
    client._client = fake_redis
    ops = RedisOperations(client)

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db = DatabaseManager(db_path)
    db.initialize()

    yield LatencyWriter(ops, db)
    os.unlink(db_path)


def test_emit_writes_to_stream(writer):
    event = LatencyEvent(
        cycle_id="cycle_001",
        agent_name="ta_agent",
        stage_name="signal_generation",
        start_ms=1000,
        end_ms=1050,
    )
    writer.emit(event)
    entries = writer._ops.stream_range("latency:events")
    assert len(entries) == 1


def test_track_stage_context_manager(writer):
    with writer.track_stage("cycle_001", "ta_agent", "signal_generation"):
        time.sleep(0.01)
    entries = writer._ops.stream_range("latency:events")
    assert len(entries) == 1
    _id, fields = entries[0]
    assert fields["agent_name"] == "ta_agent"
    assert int(fields["duration_ms"]) >= 10
    assert fields["status"] == "success"


def test_track_stage_records_failure(writer):
    with pytest.raises(ValueError):
        with writer.track_stage("cycle_001", "ta_agent", "bad_stage"):
            raise ValueError("oops")
    entries = writer._ops.stream_range("latency:events")
    _id, fields = entries[0]
    assert fields["status"] == "failure"
    assert "oops" in fields["error_msg"]


def test_archive_to_sqlite(writer):
    for i in range(3):
        event = LatencyEvent(
            cycle_id=f"cycle_{i:03d}",
            agent_name="ta_agent",
            stage_name="signal_generation",
            start_ms=1000 * i,
            end_ms=1000 * i + 50,
        )
        writer.emit(event)
    writer.archive_to_sqlite()
    rows = writer._db.execute("SELECT COUNT(*) FROM latency_events").fetchone()[0]
    assert rows == 3
