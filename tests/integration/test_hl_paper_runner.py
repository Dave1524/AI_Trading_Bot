"""HL-PR-10: End-to-end integration test for the paper trading runner.

Replays 100 synthetic Signal events through the OMS gate chain and asserts:
- Metrics are incremented correctly.
- Trade logs are written to fakeredis on fills.
- HealthChecker returns expected values.
- Kill switch and circuit breaker gates reject orders correctly.
- Throughput: 100 events processed in < 1.0s.
"""

from __future__ import annotations

import time

import fakeredis
import pytest

from config.schema import RedisConfig
from domain.types import Side
from execution.oms import FillResult, OrderManagementSystem, Position
from monitoring.health import HealthChecker
from monitoring.metrics import MetricsEmitter
from execution.paper_sim import PaperSim
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_kill_switch import HLKillSwitch
from risk.hl_limits import HLRiskLimits
from strategy.base import Signal


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_redis_ops():
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


@pytest.fixture
def kill_switch(fake_redis_ops):
    return HLKillSwitch(fake_redis_ops)


@pytest.fixture
def circuit_breaker(fake_redis_ops):
    return HLCircuitBreaker(fake_redis_ops, {})


@pytest.fixture
def risk_limits():
    # Very permissive — let almost everything through
    return HLRiskLimits(
        {
            "daily_loss_cap_pct": 1.0,
            "max_position_pct": 1.0,
            "max_total_exposure_pct": 100.0,
        }
    )


@pytest.fixture
def paper_sim():
    return PaperSim()


@pytest.fixture
def oms(paper_sim, risk_limits, kill_switch, circuit_breaker, fake_redis_ops):
    return OrderManagementSystem(
        paper_sim=paper_sim,
        risk_limits=risk_limits,
        kill_switch=kill_switch,
        circuit_breaker=circuit_breaker,
        redis_ops=fake_redis_ops,
        capital_usd=10_000.0,
    )


@pytest.fixture
def metrics_emitter(fake_redis_ops):
    return MetricsEmitter(fake_redis_ops)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

L2_SNAPSHOT = {
    "asks": [[100.0, 1000.0]],
    "bids": [[99.0, 1000.0]],
}

ORACLE_PX = 100.0
MID_PX = 99.5


def make_signal(i: int = 0) -> Signal:
    return Signal(
        symbol="BTC",
        side=Side.LONG,
        size=0.1,
        confidence=0.7,
        setup_id="hl_trend_continuation",
        exchange_ts=int(time.time() * 1000) + i,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_end_to_end_replay_metrics(oms, metrics_emitter, fake_redis_ops):
    """Feed 100 synthetic signals and verify metrics and trade logs are written."""
    start = time.time()

    for i in range(100):
        signal = make_signal(i)
        result = oms.submit(signal, l2_snapshot=L2_SNAPSHOT, oracle_px=ORACLE_PX, mid_px=MID_PX)
        if result.filled:
            metrics_emitter.increment("fills_total")
        else:
            metrics_emitter.increment("rejects_total")
        metrics_emitter.increment("signals_total")

    elapsed = time.time() - start
    assert elapsed < 1.0, f"Throughput gate failed: {elapsed:.3f}s for 100 events"

    all_metrics = metrics_emitter.get_all()
    assert int(all_metrics.get("signals_total", 0)) == 100

    fills = int(all_metrics.get("fills_total", 0))
    rejects = int(all_metrics.get("rejects_total", 0))
    assert fills + rejects == 100

    # At least one trade log should exist when fills occurred
    if fills > 0:
        keys = fake_redis_ops.keys_scan("hl:trade_log:*", count=200)
        assert len(keys) >= 1, "Expected at least one hl:trade_log:* key after fills"


def test_kill_switch_gate_rejects(oms, kill_switch):
    """Kill switch active → all submits rejected with reason='kill_switch'."""
    kill_switch.activate("integration_test")
    result = oms.submit(make_signal(), l2_snapshot=L2_SNAPSHOT, oracle_px=ORACLE_PX, mid_px=MID_PX)
    assert result.filled is False
    assert result.reject_reason == "kill_switch"


def test_circuit_breaker_gate_rejects(oms, circuit_breaker, kill_switch):
    """Circuit breaker tripped → submit rejected with reason='circuit_breaker'."""
    kill_switch.deactivate()
    circuit_breaker.reset()

    # Trip by recording max consecutive rejects (default threshold = 5)
    for _ in range(5):
        circuit_breaker.record_reject()
    assert circuit_breaker.is_tripped()

    result = oms.submit(make_signal(), l2_snapshot=L2_SNAPSHOT, oracle_px=ORACLE_PX, mid_px=MID_PX)
    assert result.filled is False
    assert result.reject_reason == "circuit_breaker"


def test_no_market_data_rejects(oms, kill_switch, circuit_breaker):
    """No l2_snapshot → rejected with reason='no_market_data'."""
    kill_switch.deactivate()
    circuit_breaker.reset()
    result = oms.submit(make_signal(), l2_snapshot=None, oracle_px=ORACLE_PX, mid_px=MID_PX)
    assert result.filled is False
    assert result.reject_reason == "no_market_data"


def test_health_checker_defaults(fake_redis_ops, kill_switch):
    """HealthChecker returns expected defaults when system is idle."""

    class StubWsClient:
        def get_stats(self):
            return {"subscription_count": 0, "disconnect_count": 0}

    checker = HealthChecker(StubWsClient(), fake_redis_ops, kill_switch)
    kill_switch.deactivate()
    health = checker.check()

    assert health["data_fresh"] is True  # system:data_stale absent → fresh
    assert health["kill_switch_active"] is False
    assert "ws_connected" in health
    assert isinstance(health["last_event_age_sec"], float)
    assert health["last_event_age_sec"] >= 0.0


def test_health_checker_kill_switch_active(fake_redis_ops, kill_switch):
    """HealthChecker reflects kill switch activation."""

    class StubWsClient:
        def get_stats(self):
            return {"subscription_count": 2, "disconnect_count": 0}

    kill_switch.activate("health_test")
    checker = HealthChecker(StubWsClient(), fake_redis_ops, kill_switch)
    health = checker.check()
    assert health["kill_switch_active"] is True
    assert health["ws_connected"] is True


def test_health_checker_data_stale(fake_redis_ops, kill_switch):
    """HealthChecker data_fresh=False when system:data_stale='1'."""
    from redis_layer.keys import system_data_stale

    class StubWsClient:
        def get_stats(self):
            return {"subscription_count": 1}

    fake_redis_ops.string_set(system_data_stale(), "1")
    kill_switch.deactivate()
    checker = HealthChecker(StubWsClient(), fake_redis_ops, kill_switch)
    health = checker.check()
    assert health["data_fresh"] is False


def test_health_checker_record_event(fake_redis_ops, kill_switch):
    """record_event() resets last_event_age_sec to near zero."""

    class StubWsClient:
        def get_stats(self):
            return {"subscription_count": 1}

    checker = HealthChecker(StubWsClient(), fake_redis_ops, kill_switch)
    time.sleep(0.05)
    checker.record_event()
    health = checker.check()
    assert health["last_event_age_sec"] < 0.1


def test_metrics_emitter_get_all_empty(fake_redis_ops):
    """get_all() returns {} when no metrics have been set."""
    emitter = MetricsEmitter(fake_redis_ops)
    assert emitter.get_all() == {}


def test_metrics_emitter_increment_and_set(fake_redis_ops):
    """increment and set write correct values to Redis."""
    emitter = MetricsEmitter(fake_redis_ops)
    emitter.increment("fills_total")
    emitter.increment("fills_total")
    emitter.increment("rejects_total", by=3)
    emitter.set("last_cycle_ts", 1234567890.0)

    all_metrics = emitter.get_all()
    assert int(all_metrics["fills_total"]) == 2
    assert int(all_metrics["rejects_total"]) == 3
    assert all_metrics["last_cycle_ts"] == "1234567890.0"
