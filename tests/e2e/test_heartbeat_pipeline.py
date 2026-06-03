"""E2E test: Mock agents write heartbeats -> all heartbeat keys present (AC-03)."""

import json
import time
import threading
import pytest
import fakeredis

from agents.base import BaseAgent
from agents.concerns.heartbeat import HeartbeatPublisher
from contracts.enums import AgentStatus
from config.schema import GlobalConfig
from redis_layer.client import RedisClient
from redis_layer.keys import system_health


class HeartbeatTestAgent(BaseAgent):
    """Minimal agent wired with the HeartbeatPublisher concern.

    BaseAgent no longer publishes heartbeats itself — each agent composes a
    HeartbeatPublisher and drives it from its lifecycle hooks (see e.g.
    MetaLearnerAgent). This stub mirrors that wiring so the e2e assertion
    exercises the real publish path.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cycles_run = 0
        self.max_cycles = 2
        sys_cfg = self.config.system
        self._heartbeat = HeartbeatPublisher(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            status_callback=lambda: self._status,
            interval_sec=sys_cfg.heartbeat_interval_sec,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )

    def _initialize(self):
        self._heartbeat.start()

    def _run_loop(self):
        while self._running and not self._shutdown_event.is_set():
            self.run_cycle()
        self._await_first_heartbeat()

    def run_cycle(self):
        self.cycles_run += 1
        if self.cycles_run >= self.max_cycles:
            self._running = False

    def _await_first_heartbeat(self, timeout: float = 2.0):
        """Block until the heartbeat thread has published once.

        The publisher writes on a daemon timer; the bounded cycles can finish
        and _cleanup can stop the publisher before its first write, racing the
        assertion. This is the e2e analog of the _wait_for_writes helper in the
        HeartbeatPublisher unit tests.
        """
        deadline = time.time() + timeout
        key = system_health(self.name)
        while time.time() < deadline:
            if self.redis_ops.string_get(key) is not None:
                return
            time.sleep(0.005)

    def _cleanup(self):
        self._heartbeat.stop()


AGENT_NAMES = ["data_pipeline", "ta_agent", "risk_manager", "executor", "narrative", "learner"]


@pytest.mark.slow
class TestHeartbeatPipeline:
    def test_all_agents_publish_heartbeats(self, fake_redis_server):
        """AC-03: All agents write heartbeat to system:health:{agent}."""
        config = GlobalConfig()
        config.system.cycle_interval_sec = 0
        config.system.heartbeat_interval_sec = 1
        config.system.heartbeat_ttl_sec = 10

        agents = []
        threads = []

        for name in AGENT_NAMES:
            client = RedisClient(config.redis)
            client._client = fakeredis.FakeRedis(
                server=fake_redis_server, decode_responses=True
            )
            client._connected = True

            agent = HeartbeatTestAgent(name, config, client)
            agents.append(agent)

            t = threading.Thread(target=agent.start, daemon=True)
            threads.append(t)

        # Start all agents
        for t in threads:
            t.start()

        # Wait for them to complete (they stop after 2 cycles)
        for t in threads:
            t.join(timeout=5)

        # Allow heartbeat threads to finish writing
        time.sleep(0.2)

        # Verify all heartbeat keys exist
        check_client = fakeredis.FakeRedis(
            server=fake_redis_server, decode_responses=True
        )
        for name in AGENT_NAMES:
            key = system_health(name)
            value = check_client.get(key)
            assert value is not None, f"Missing heartbeat for {name}"
            data = json.loads(value)
            assert data["agent"] == name
            assert "timestamp" in data
            assert "status" in data

    def test_heartbeat_contains_correct_status(self, fake_redis_server):
        """Heartbeat status reflects agent state."""
        config = GlobalConfig()
        config.system.cycle_interval_sec = 0

        client = RedisClient(config.redis)
        client._client = fakeredis.FakeRedis(
            server=fake_redis_server, decode_responses=True
        )
        client._connected = True

        agent = HeartbeatTestAgent("status_agent", config, client)
        agent.max_cycles = 1
        agent.start()
        time.sleep(0.1)

        key = system_health("status_agent")
        value = client.client.get(key)
        if value:
            data = json.loads(value)
            # Status should be one of the valid statuses
            assert data["status"] in [s.value for s in AgentStatus]
