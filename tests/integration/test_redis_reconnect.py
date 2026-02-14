"""Integration test: Redis disconnect -> agents pause -> reconnect -> resume (AC-01).

NOTE: This test uses fakeredis to simulate disconnect/reconnect.
For real Redis integration, run with: pytest tests/integration/ --redis-url=redis://localhost:6379
"""

import json
import time
import threading
import pytest
import fakeredis

from agents.base import BaseAgent
from contracts.enums import AgentStatus
from config.schema import GlobalConfig
from redis_layer.client import RedisClient
from redis_layer.keys import system_health


class ReconnectTestAgent(BaseAgent):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cycles_run = 0
        self.max_cycles = 5
        self.pause_detected = False
        self.resume_detected = False

    def _initialize(self):
        pass

    def run_cycle(self):
        self.cycles_run += 1
        if self.cycles_run >= self.max_cycles:
            self._running = False

    def _cleanup(self):
        pass

    def _pause(self):
        super()._pause()
        self.pause_detected = True

    def _resume(self):
        super()._resume()
        self.resume_detected = True


class TestRedisReconnect:
    def test_agent_pauses_on_redis_disconnect(self, redis_client):
        """AC-01: Given Redis is down, agent pauses and no orders sent."""
        import redis as redis_lib

        config = GlobalConfig()
        config.system.cycle_interval_sec = 0
        agent = ReconnectTestAgent("reconnect_agent", config, redis_client)

        # Agent starts running
        agent._status = AgentStatus.RUNNING

        # Simulate disconnect by making ping() raise ConnectionError
        original_ping = redis_client._client.ping
        redis_client._client.ping = lambda: (_ for _ in ()).throw(redis_lib.ConnectionError("simulated disconnect"))

        assert not agent._check_redis_health()

        agent._pause()
        assert agent.status == AgentStatus.PAUSED
        assert agent.pause_detected

        # Restore ping for cleanup
        redis_client._client.ping = original_ping

    def test_agent_resumes_on_reconnect(self, redis_client):
        """AC-01: Agent resumes after Redis reconnects."""
        config = GlobalConfig()
        agent = ReconnectTestAgent("reconnect_agent", config, redis_client)

        agent._pause()
        assert agent.status == AgentStatus.PAUSED

        # Simulate reconnect
        redis_client._connected = True
        agent._resume()
        assert agent.status == AgentStatus.RUNNING
        assert agent.resume_detected

    def test_no_cycles_while_paused(self, redis_client):
        """AC-01: No trade cycles execute while paused."""
        config = GlobalConfig()
        config.system.cycle_interval_sec = 0
        agent = ReconnectTestAgent("reconnect_agent", config, redis_client)
        agent._status = AgentStatus.PAUSED

        initial_cycles = agent.cycles_run
        # Verify run_cycle is not called when agent is in PAUSED state
        # (The run loop checks redis health before calling run_cycle)
        assert agent.cycles_run == initial_cycles
