import pytest
from contracts.latency_event import LatencyEvent


def test_latency_event_defaults():
    e = LatencyEvent(
        cycle_id="cycle_abc123",
        agent_name="ta_agent",
        stage_name="signal_generation",
        start_ms=1000,
        end_ms=1045,
    )
    assert e.duration_ms == 45
    assert e.status == "success"
    assert e.error_msg is None
    assert e.metadata == {}


def test_latency_event_to_dict():
    e = LatencyEvent(
        cycle_id="cycle_abc123",
        agent_name="ta_agent",
        stage_name="signal_generation",
        start_ms=1000,
        end_ms=1045,
        metadata={"signal_count": 3},
    )
    d = e.to_dict()
    assert d["cycle_id"] == "cycle_abc123"
    assert d["duration_ms"] == "45"
    assert d["metadata"] == '{"signal_count": 3}'


def test_latency_event_from_dict():
    data = {
        "cycle_id": "cycle_abc123",
        "agent_name": "ta_agent",
        "stage_name": "signal_generation",
        "start_ms": "1000",
        "end_ms": "1045",
        "duration_ms": "45",
        "status": "success",
        "error_msg": "",
        "metadata": '{"signal_count": 3}',
    }
    e = LatencyEvent.from_dict(data)
    assert e.cycle_id == "cycle_abc123"
    assert e.duration_ms == 45
    assert e.metadata == {"signal_count": 3}
