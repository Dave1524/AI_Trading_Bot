"""Unit tests for BaseAgent — lifecycle, heartbeat, latency, error handling."""

import json
import time
import threading
import pytest

from agents.base import BaseAgent, COLD_START_WEIGHTS
from contracts.enums import AgentStatus
from config.schema import GlobalConfig
from redis_layer.client import RedisClient
from redis_layer.keys import system_health, learner_weights_current


class MockAgent(BaseAgent):
    """Concrete agent for testing."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cycles_run = 0
        self.max_cycles = 3
        self.initialized = False
        self.cleaned_up = False
        self.cycle_callback = None

    def _initialize(self):
        self.initialized = True

    def run_cycle(self):
        self.cycles_run += 1
        if self.cycle_callback:
            self.cycle_callback()
        if self.cycles_run >= self.max_cycles:
            self._running = False

    def _cleanup(self):
        self.cleaned_up = True


@pytest.fixture
def mock_agent(redis_client):
    config = GlobalConfig()
    # Speed up tests
    config.system.cycle_interval_sec = 0
    config.system.heartbeat_interval_sec = 1
    config.system.heartbeat_ttl_sec = 5
    return MockAgent("test_agent", config, redis_client)


class TestLifecycle:
    def test_initial_status(self, mock_agent):
        assert mock_agent.status == AgentStatus.INIT

    def test_start_runs_cycles(self, mock_agent):
        mock_agent.max_cycles = 2
        mock_agent.start()
        assert mock_agent.initialized
        assert mock_agent.cycles_run == 2
        assert mock_agent.cleaned_up
        assert mock_agent.status == AgentStatus.STOPPED

    def test_stop_is_idempotent(self, mock_agent):
        mock_agent._status = AgentStatus.STOPPED
        mock_agent.stop()  # Should not raise

    def test_init_failure_enters_safe_state(self, redis_client):
        config = GlobalConfig()
        config.system.cycle_interval_sec = 0

        class FailInitAgent(BaseAgent):
            def _initialize(self):
                raise RuntimeError("init boom")
            def run_cycle(self):
                pass
            def _cleanup(self):
                pass

        agent = FailInitAgent("fail_agent", config, redis_client)
        agent.start()
        assert agent.status == AgentStatus.HALTED


class TestHeartbeat:
    def test_heartbeat_writes_to_redis(self, mock_agent, redis_client):
        """AC-03: Heartbeat writes to system:health:{agent}."""
        mock_agent.max_cycles = 1
        mock_agent.config.system.cycle_interval_sec = 0

        mock_agent.start()
        # Give heartbeat thread a moment to write
        time.sleep(0.1)

        key = system_health("test_agent")
        value = redis_client.client.get(key)
        assert value is not None
        data = json.loads(value)
        assert data["agent"] == "test_agent"
        assert "timestamp" in data
        assert "status" in data


class TestLatencyGuard:
    def test_latency_within_budget(self, mock_agent):
        """AC-02: Cycle runs when within budget."""
        start = time.time()
        assert mock_agent._check_latency_budget(start)

    def test_latency_exceeds_budget(self, mock_agent):
        """AC-02: Cycle skipped when budget exceeded."""
        # Set start time far in the past to simulate > 500ms
        start = time.time() - 1.0
        assert not mock_agent._check_latency_budget(start)


class TestSafeState:
    def test_enter_safe_state(self, mock_agent):
        """AC-05: Agent halts on safe state entry."""
        mock_agent._enter_safe_state("test_reason")
        assert mock_agent.status == AgentStatus.HALTED
        assert not mock_agent._running

    def test_safe_state_writes_halt_heartbeat(self, mock_agent, redis_client):
        mock_agent._enter_safe_state("drawdown_exceeded")
        key = system_health("test_agent")
        value = redis_client.client.get(key)
        assert value is not None
        data = json.loads(value)
        assert data["status"] == "HALTED"
        assert data["reason"] == "drawdown_exceeded"


class TestColdStartWeights:
    def test_cold_start_when_no_weights(self, mock_agent):
        weights = mock_agent.get_current_weights()
        assert weights == COLD_START_WEIGHTS
        assert weights["ta"] == 1.0
        assert weights["narrative"] == 0.0
        assert weights["learner"] == 0.0

    def test_reads_stored_weights(self, mock_agent, redis_client):
        redis_client.client.hset(
            learner_weights_current(),
            mapping={"ta": "0.7", "narrative": "0.2", "learner": "0.1"},
        )
        weights = mock_agent.get_current_weights()
        assert weights["ta"] == 0.7
        assert weights["narrative"] == 0.2
        assert weights["learner"] == 0.1


class TestRedisHealthCheck:
    def test_pause_on_disconnect(self, mock_agent):
        mock_agent._pause()
        assert mock_agent.status == AgentStatus.PAUSED

    def test_resume_after_reconnect(self, mock_agent):
        mock_agent._pause()
        mock_agent._resume()
        assert mock_agent.status == AgentStatus.RUNNING


class TestRunLoopCoverage:
    def test_run_loop_redis_health_fail_pauses_and_resumes(self, mock_agent):
        """AC-01: Redis health fail → pause → wait → resume → continue cycles."""
        health_results = [False, True]  # First call fails, second succeeds
        health_idx = [0]

        original_check = mock_agent._check_redis_health

        def mock_check():
            if health_idx[0] < len(health_results):
                result = health_results[health_idx[0]]
                health_idx[0] += 1
                return result
            return True

        # Mock reconnect to succeed immediately
        def mock_reconnect(base_delay=1.0, max_delay=30.0):
            return True

        mock_agent._check_redis_health = mock_check
        mock_agent.redis_client.reconnect = mock_reconnect
        mock_agent.max_cycles = 1
        mock_agent._status = AgentStatus.RUNNING
        mock_agent._running = True

        mock_agent._run_loop()
        assert mock_agent.cycles_run == 1
        # Agent should have resumed to RUNNING (or STOPPED after loop)

    def test_run_loop_cycle_error_enters_safe_state(self, mock_agent):
        """Cycle error → HALTED safe state."""
        def boom():
            raise RuntimeError("cycle exploded")

        mock_agent.cycle_callback = boom
        mock_agent._status = AgentStatus.RUNNING
        mock_agent._running = True

        mock_agent._run_loop()
        assert mock_agent.status == AgentStatus.HALTED
        assert not mock_agent._running

    def test_wait_for_redis_shutdown_during_wait(self, mock_agent):
        """_wait_for_redis returns when shutdown event is set."""
        mock_agent._shutdown_event.set()
        mock_agent.redis_client.reconnect = lambda **kw: False
        # Should return immediately without blocking
        mock_agent._wait_for_redis()

    def test_signal_handler_sets_shutdown(self, mock_agent):
        """_signal_handler sets shutdown event and _running=False."""
        mock_agent._running = True
        mock_agent._signal_handler(15, None)  # SIGTERM
        assert mock_agent._shutdown_event.is_set()
        assert not mock_agent._running
