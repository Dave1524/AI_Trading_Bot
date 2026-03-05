"""Tests for AC-L-01 through AC-L-06: cycle/settlement latency tracking.
Also covers HL-PR-14 integration tests for GET /api/hl/metrics/latency/summary.
"""

import time
import pytest
from unittest.mock import patch, MagicMock

from fastapi.testclient import TestClient

from redis_layer.operations import RedisOperations
from redis_layer.keys import (
    executor_decisions,
    hl_latency,
    metrics_latency_cycle,
    metrics_latency_settlement,
)


# ── Helpers ─────────────────────────────────────────────────────────────────

def _make_minimal_agent(default_config, redis_client):
    from agents.base import BaseAgent

    class MinAgent(BaseAgent):
        def _initialize(self): pass
        def run_cycle(self): pass
        def _cleanup(self): pass

    return MinAgent("test_agent", default_config, redis_client)


# ── AC-L-01: cycle sorted set write ─────────────────────────────────────────

def test_run_loop_writes_cycle_latency(redis_client, redis_ops, default_config):
    """After one cycle completes, metrics:latency:cycle has >= 1 entry."""
    default_config.system.cycle_interval_sec = 0
    agent = _make_minimal_agent(default_config, redis_client)
    agent._running = True  # must be True for the loop to enter

    def _one_shot():
        agent._running = False

    agent.run_cycle = _one_shot
    agent._run_loop()

    entries = redis_ops.sorted_set_range(metrics_latency_cycle(), "-inf", "+inf")
    assert len(entries) >= 1


def test_cycle_sorted_set_capped_at_1000(redis_ops):
    """sorted_set_trim keeps only the 1000 most-recent cycle latency entries."""
    key = metrics_latency_cycle()
    for i in range(1001):
        redis_ops.sorted_set_add(key, {str(i): float(i)})
    redis_ops.sorted_set_trim(key, 1000)
    entries = redis_ops.sorted_set_range(key, "-inf", "+inf")
    assert len(entries) == 1000


# ── AC-L-02: SLA breach warning ──────────────────────────────────────────────

def test_sla_breach_warning_emitted(redis_client, default_config, caplog, monkeypatch):
    """A cycle reporting 600ms emits log.warning with event=sla_breach."""
    import logging
    import agents.base as base_module

    default_config.system.cycle_interval_sec = 0
    default_config.system.critical_path_budget_ms = 10000  # prevent latency guard firing
    agent = _make_minimal_agent(default_config, redis_client)
    agent._running = True  # must be True for the loop to enter

    def _one_shot():
        agent._running = False

    agent.run_cycle = _one_shot
    monkeypatch.setattr(base_module, "elapsed_ms", lambda _start: 600.0)

    with caplog.at_level(logging.WARNING, logger="polyscalper.agent"):
        agent._run_loop()

    assert "event=sla_breach" in caplog.text


# ── AC-L-03: settlement sorted set write ─────────────────────────────────────

def test_process_market_writes_settlement_latency(
    redis_client, redis_ops, default_config, tmp_path
):
    """_process_market writes to metrics:latency:settlement at decision exit."""
    from agents.executor_agent import ExecutorAgent
    from contracts import LearnerWeights

    default_config.storage.sqlite_path = str(tmp_path / "latency.db")
    default_config.executor.paper_mode = True
    default_config.executor.paper_capital_usd = 100.0

    agent = ExecutorAgent(default_config, redis_client)
    agent._initialize()

    # No TA signal in Redis → fused.direction = None → settlement write fires
    agent._process_market(
        cycle_id="c_test_001",
        market_id="mkt_test",
        now_ts=time.time(),
        risk_state=MagicMock(),
        weights=LearnerWeights(ta=1.0, narrative=0.0, learner=0.0),
        min_conf=0.58,
        min_buffer_bps=5.0,
        max_slip=0.01,
    )

    entries = redis_ops.sorted_set_range(metrics_latency_settlement(), "-inf", "+inf")
    assert len(entries) >= 1
    decision_entries = redis_ops.stream_range(executor_decisions())
    assert any(
        fields.get("market_id") == "mkt_test"
        and fields.get("decision") == "skip_market"
        and fields.get("reason") == "signal_abstain"
        for _id, fields in decision_entries
    )


# ── AC-L-04: hypothesis_outcomes table write ─────────────────────────────────

def test_settle_paper_trade_writes_hypothesis_outcomes(
    redis_client, redis_ops, default_config, tmp_path
):
    """Settlement writes hypothesis_ids and outcome to hypothesis_outcomes table."""
    from agents.executor_agent import ExecutorAgent
    from executor.paper_position_tracker import PaperPosition
    from storage.database import DatabaseManager

    default_config.storage.sqlite_path = str(tmp_path / "latency.db")
    default_config.executor.paper_mode = True
    default_config.executor.paper_capital_usd = 100.0

    storage_db = DatabaseManager(str(tmp_path / "trades.db"))
    storage_db.initialize()

    agent = ExecutorAgent(default_config, redis_client, storage_db=storage_db)
    agent._initialize()

    market_id = "mkt_hyp_test"
    now_ts = time.time()
    hyp_ids_str = '["wyckoff_spring"]'

    position = PaperPosition(
        trade_id="t_hyp_001",
        market_id=market_id,
        direction="YES",
        size=10.0,
        entry_odds=0.5,
        entry_time=now_ts - 120,    # 2 min old
        time_horizon_sec=60,         # 1-min horizon → expired
        time_in_trade_exit_sec=300,
        price_below=None,
        price_above=None,
        expected_cost_bps=50.0,
        setup_id="wyckoff_spring",
        order_intent="MAKER_LIMIT",
        gas_usd=0.01,
        hypothesis_ids=hyp_ids_str,
    )
    agent._position_tracker.store(position)
    agent._market_ids = [market_id]

    # Publish market odds above entry → direction YES → WIN
    redis_ops.hash_set(
        f"market:{market_id}:odds", {"mid": "0.65", "slug": "test-slug"}
    )

    agent._settle_open_positions(now_ts)

    conn = storage_db.connection
    cursor = conn.execute(
        "SELECT hypothesis_ids, outcome, market_id FROM hypothesis_outcomes"
    )
    row = cursor.fetchone()
    assert row is not None, "hypothesis_outcomes row was not written"
    hyp_col, outcome_col, mkt_col = row
    assert mkt_col == market_id
    assert "wyckoff_spring" in hyp_col


# ── AC-L-05: stats endpoint happy path ───────────────────────────────────────

def test_get_latency_stats(redis_ops):
    """Stats endpoint returns correct percentiles and SLA breach count."""
    from dashboard_api.main import app

    # Seed cycle latency: values 50–450 plus 600 (one breach)
    cycle_key = metrics_latency_cycle()
    for ms in [50, 100, 150, 200, 250, 300, 350, 400, 450, 600]:
        redis_ops.sorted_set_add(cycle_key, {str(ms): float(ms)})

    # Seed settlement latency: 5 values
    settlement_key = metrics_latency_settlement()
    for ms in [30, 60, 90, 120, 150]:
        redis_ops.sorted_set_add(settlement_key, {str(ms): float(ms)})

    client = TestClient(app)
    with patch("dashboard_api.routes.latency._get_redis_ops", return_value=redis_ops):
        resp = client.get("/api/metrics/latency/stats")

    assert resp.status_code == 200
    data = resp.json()
    assert data["sla_ms"] == 500
    assert data["cycle"]["sample_count"] == 10
    assert data["cycle"]["p50_ms"] == 300.0   # values[5] of 10-element sorted list
    assert data["cycle"]["max_ms"] == 600.0
    assert data["sla_breach_count_last_100"] == 1  # only 600ms > 500ms
    assert data["settlement"]["sample_count"] == 5


# ── AC-L-06: empty data returns zeros ────────────────────────────────────────

def test_get_latency_stats_empty(redis_ops):
    """Stats endpoint returns zeros when no latency data exists."""
    from dashboard_api.main import app

    client = TestClient(app)
    with patch("dashboard_api.routes.latency._get_redis_ops", return_value=redis_ops):
        resp = client.get("/api/metrics/latency/stats")

    assert resp.status_code == 200
    data = resp.json()
    assert data["cycle"]["sample_count"] == 0
    assert data["cycle"]["p50_ms"] == 0
    assert data["settlement"]["sample_count"] == 0
    assert data["sla_breach_count_last_100"] == 0


# ── HL-PR-14: GET /api/hl/metrics/latency/summary ────────────────────────────

def test_hl_latency_summary_ingest(redis_ops):
    """Seed hl:latency:ingest with 10 values; assert stage appears with correct metadata."""
    from dashboard_api.main import app

    key = hl_latency("ingest")
    # Use values 0–45ms (all below 50ms budget) to ensure breached=False
    for i in range(10):
        ms = float(i * 5)  # 0, 5, 10, ..., 45
        redis_ops.sorted_set_add(key, {f"t{i}:{ms}": ms})

    client = TestClient(app)
    with patch("dashboard_api.routes.latency._get_redis_ops", return_value=redis_ops):
        resp = client.get("/api/hl/metrics/latency/summary")

    assert resp.status_code == 200
    data = resp.json()
    assert len(data["stages"]) == 1
    stage = data["stages"][0]
    assert stage["stage_name"] == "ingest"
    assert stage["count"] == 10
    assert stage["budget_ms"] == 50.0
    assert stage["breached"] is False


def test_hl_latency_summary_e2e_breach(redis_ops):
    """Seed hl:latency:e2e with values all at 250ms; assert breached_stages == ['e2e']."""
    from dashboard_api.main import app

    key = hl_latency("e2e")
    for i in range(20):
        redis_ops.sorted_set_add(key, {f"t{i}:250.000": 250.0})

    client = TestClient(app)
    with patch("dashboard_api.routes.latency._get_redis_ops", return_value=redis_ops):
        resp = client.get("/api/hl/metrics/latency/summary")

    assert resp.status_code == 200
    data = resp.json()
    assert data["breached_stages"] == ["e2e"]
    assert data["stages"][0]["breached"] is True


def test_hl_latency_summary_empty(redis_ops):
    """Empty Redis → GET /api/hl/metrics/latency/summary returns stages==[], status 200."""
    from dashboard_api.main import app

    client = TestClient(app)
    with patch("dashboard_api.routes.latency._get_redis_ops", return_value=redis_ops):
        resp = client.get("/api/hl/metrics/latency/summary")

    assert resp.status_code == 200
    data = resp.json()
    assert data["stages"] == []
    assert data["breached_stages"] == []
