"""Integration test: Sync > 500ms -> abstain (AC-02)."""

import time
import pytest

from agents.base import BaseAgent
from contracts.enums import AgentStatus
from config.schema import GlobalConfig
from redis_layer.client import RedisClient


class LatencyTestAgent(BaseAgent):
    def __init__(self, *args, cycle_delay_ms=0, **kwargs):
        super().__init__(*args, **kwargs)
        self.cycle_delay_ms = cycle_delay_ms
        self.cycles_run = 0
        self.cycles_skipped = 0
        self.max_cycles = 3

    def _initialize(self):
        pass

    def run_cycle(self):
        if self.cycle_delay_ms > 0:
            time.sleep(self.cycle_delay_ms / 1000.0)
        self.cycles_run += 1
        if self.cycles_run >= self.max_cycles:
            self._running = False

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
        config = GlobalConfig()
        config.system.critical_path_budget_ms = 500
        agent = LatencyTestAgent("slow_agent", config, redis_client)

        # Simulate a cycle that started 600ms ago
        fake_start = time.time() - 0.6
        assert not agent._check_latency_budget(fake_start)

    def test_latency_check_within_budget(self, redis_client):
        """AC-02: Verify latency check passes when under budget."""
        config = GlobalConfig()
        config.system.critical_path_budget_ms = 500
        agent = LatencyTestAgent("fast_agent", config, redis_client)

        start = time.time()
        assert agent._check_latency_budget(start)
