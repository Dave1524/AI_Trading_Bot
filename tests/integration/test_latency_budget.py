"""Integration test: Sync > 500ms -> abstain (AC-02).

Latency budget enforcement moved from BaseAgent to LatencyGuard (Audit #6).
Behavior is unchanged; tests now exercise LatencyGuard.check() directly.
"""

import threading
import time

from agents.base import BaseAgent
from agents.concerns import LatencyGuard, SafeStateManager, SyncCycleLoop
from config.schema import GlobalConfig


class LatencyTestAgent(BaseAgent):
    def __init__(self, *args, cycle_delay_ms=0, **kwargs):
        super().__init__(*args, **kwargs)
        self.cycle_delay_ms = cycle_delay_ms
        self.cycles_run = 0
        self.max_cycles = 3

    def _initialize(self):
        pass

    def run_cycle(self):
        if self.cycle_delay_ms > 0:
            time.sleep(self.cycle_delay_ms / 1000.0)
        self.cycles_run += 1
        if self.cycles_run >= self.max_cycles:
            self._running = False

    def _run_loop(self):
        safe_state = SafeStateManager(self.name, self.redis_ops, ttl_sec=5)
        guard = LatencyGuard(
            self.name, budget_ms=self.config.system.critical_path_budget_ms
        )
        loop = SyncCycleLoop(
            agent_name=self.name,
            shutdown_event=self._shutdown_event,
            run_cycle=self.run_cycle,
            interval_sec_callable=lambda: 0.0,
            safe_state=safe_state,
            latency_guard=guard,
            running_callback=lambda: self._running,
        )
        loop.run()

    def _cleanup(self):
        pass


class TestLatencyBudget:
    def test_cycle_runs_within_budget(self, redis_client):
        """AC-02: Cycle executes when within 500ms budget."""
        config = GlobalConfig()
        config.system.cycle_interval_sec = 0
        config.system.critical_path_budget_ms = 500
        agent = LatencyTestAgent("fast_agent", config, redis_client)
        agent.max_cycles = 2
        agent.start()
        assert agent.cycles_run == 2

    def test_latency_check_exceeds_budget(self, redis_client):
        """AC-02: Verify latency check detects overrun."""
        guard = LatencyGuard("slow_agent", budget_ms=500)
        fake_start = time.time() - 0.6
        assert not guard.check(fake_start)

    def test_latency_check_within_budget(self, redis_client):
        """AC-02: Verify latency check passes when under budget."""
        guard = LatencyGuard("fast_agent", budget_ms=500)
        assert guard.check(time.time())
