"""Unit tests for BaseAgent — lifecycle orchestration only."""

import pytest

from agents.base import BaseAgent
from contracts.enums import AgentStatus
from config.schema import GlobalConfig


class MockAgent(BaseAgent):
    """Concrete agent for testing — lifecycle only, no concerns."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cycles_run = 0
        self.max_cycles = 3
        self.initialized = False
        self.cleaned_up = False

    def _initialize(self):
        self.initialized = True

    def _run_loop(self):
        while self._running and not self._shutdown_event.is_set():
            self.cycles_run += 1
            if self.cycles_run >= self.max_cycles:
                self._running = False

    def _cleanup(self):
        self.cleaned_up = True


@pytest.fixture
def mock_agent(redis_client):
    config = GlobalConfig()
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

            def _run_loop(self):
                pass

            def _cleanup(self):
                pass

        agent = FailInitAgent("fail_agent", config, redis_client)
        agent.start()
        # Init failure: BaseAgent sets in-process status to HALTED and returns
        # before reaching stop(). Redis-side HALTED heartbeat is each subclass's
        # responsibility via SafeStateManager.enter().
        assert agent.status == AgentStatus.HALTED

    def test_run_loop_unhandled_error_halts(self, redis_client):
        config = GlobalConfig()
        config.system.cycle_interval_sec = 0

        class BoomLoopAgent(BaseAgent):
            def _initialize(self):
                pass

            def _run_loop(self):
                raise RuntimeError("loop boom")

            def _cleanup(self):
                pass

        agent = BoomLoopAgent("boom_agent", config, redis_client)
        agent.start()
        # _run_loop raises → BaseAgent marks HALTED then stop() transitions to STOPPED.
        assert agent.status == AgentStatus.STOPPED

    def test_cleanup_error_is_logged(self, redis_client, caplog):
        config = GlobalConfig()
        config.system.cycle_interval_sec = 0

        class BadCleanupAgent(BaseAgent):
            def _initialize(self):
                pass

            def _run_loop(self):
                self._running = False

            def _cleanup(self):
                raise RuntimeError("cleanup boom")

        agent = BadCleanupAgent("bad_cleanup", config, redis_client)
        with caplog.at_level("ERROR"):
            agent.start()
        assert any("Cleanup error" in r.message for r in caplog.records)

    def test_signal_handler_sets_shutdown(self, mock_agent):
        mock_agent._running = True
        mock_agent._signal_handler(15, None)
        assert mock_agent._shutdown_event.is_set()
        assert not mock_agent._running
