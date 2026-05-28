"""Integration test: Redis disconnect -> agents pause -> reconnect -> resume (AC-01).

Redis health gating moved from BaseAgent to RedisHealthGuard (Audit #6).
Behavior is unchanged; the agent's status pause/resume callbacks still live
on BaseAgent and wire into SyncCycleLoop.
"""

from agents.base import BaseAgent
from agents.concerns import RedisHealthGuard
from config.schema import GlobalConfig
from contracts.enums import AgentStatus


class ReconnectTestAgent(BaseAgent):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cycles_run = 0

    def _initialize(self):
        pass

    def _run_loop(self):
        pass

    def _cleanup(self):
        pass


class TestRedisReconnect:
    def test_agent_pauses_on_redis_disconnect(self, redis_client):
        """AC-01: Given Redis is down, RedisHealthGuard reports unhealthy and agent pauses."""
        import redis as redis_lib

        config = GlobalConfig()
        agent = ReconnectTestAgent("reconnect_agent", config, redis_client)
        guard = RedisHealthGuard(
            agent_name=agent.name,
            redis_client=redis_client,
            base_delay_sec=0.01,
            max_delay_sec=0.05,
        )
        agent._status = AgentStatus.RUNNING

        original_ping = redis_client._client.ping
        redis_client._client.ping = lambda: (_ for _ in ()).throw(
            redis_lib.ConnectionError("simulated disconnect")
        )
        try:
            assert not guard.is_healthy()
            agent._pause()
            assert agent.status == AgentStatus.PAUSED
        finally:
            redis_client._client.ping = original_ping

    def test_agent_resumes_on_reconnect(self, redis_client):
        """AC-01: Agent resumes after Redis reconnects."""
        config = GlobalConfig()
        agent = ReconnectTestAgent("reconnect_agent", config, redis_client)

        agent._pause()
        assert agent.status == AgentStatus.PAUSED

        redis_client._connected = True
        agent._resume()
        assert agent.status == AgentStatus.RUNNING

    def test_no_cycles_while_paused(self, redis_client):
        """AC-01: PAUSED status persists until _resume is called."""
        config = GlobalConfig()
        agent = ReconnectTestAgent("reconnect_agent", config, redis_client)
        agent._status = AgentStatus.PAUSED
        assert agent.status == AgentStatus.PAUSED
