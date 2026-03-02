import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch
from dashboard_api.main import app


@pytest.fixture
def client():
    return TestClient(app)


def test_latency_summary_returns_200(client):
    with patch("dashboard_api.routes.latency._get_stream_events") as mock_events:
        mock_events.return_value = [
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 50, "status": "success", "cycle_id": "c1"},
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 80, "status": "success", "cycle_id": "c2"},
            {"agent_name": "risk_agent", "stage_name": "risk_eval",
             "duration_ms": 30, "status": "success", "cycle_id": "c1"},
        ]
        resp = client.get("/api/metrics/latency/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert "stages" in data
    assert any(s["agent_name"] == "ta_agent" for s in data["stages"])


def test_latency_events_filter_by_agent(client):
    with patch("dashboard_api.routes.latency._get_stream_events") as mock_events:
        mock_events.return_value = [
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 50, "status": "success", "cycle_id": "c1"},
            {"agent_name": "risk_agent", "stage_name": "risk_eval",
             "duration_ms": 30, "status": "success", "cycle_id": "c1"},
        ]
        resp = client.get("/api/metrics/latency?agent=ta_agent")
    assert resp.status_code == 200
    data = resp.json()
    assert all(e["agent_name"] == "ta_agent" for e in data["events"])


def test_latency_cycle_trace(client):
    with patch("dashboard_api.routes.latency._get_stream_events") as mock_events:
        mock_events.return_value = [
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 50, "status": "success", "cycle_id": "c1"},
            {"agent_name": "risk_agent", "stage_name": "risk_eval",
             "duration_ms": 30, "status": "success", "cycle_id": "c1"},
            {"agent_name": "ta_agent", "stage_name": "signal_generation",
             "duration_ms": 45, "status": "success", "cycle_id": "c2"},
        ]
        resp = client.get("/api/metrics/latency?cycle_id=c1")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["events"]) == 2
    assert all(e["cycle_id"] == "c1" for e in data["events"])
