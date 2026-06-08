"""Integration tests for NarrativeDetectionAgent (SPEC-005).

Tests agent lifecycle, Redis signal writes, OpenRouter mock integration,
and critical path non-interference.
"""

import json
import time
import threading
from unittest.mock import MagicMock, patch

import pytest

from agents.narrative_agent import NarrativeDetectionAgent
from config.schema import GlobalConfig, NarrativeAgentConfig
from config.loader import load_config
from contracts.narrative_signal import (
    NarrativeSignal,
    BIAS_YES,
    BIAS_NEUTRAL,
    SOURCE_LLM,
    SOURCE_FALLBACK,
)
from narrative.signal_writer import read_narrative_signal
from narrative.social_search import StubSocialSearch
from redis_layer.keys import signal_narrative, system_health, market_odds, market_liquidity


@pytest.fixture
def config_with_markets():
    """Config with market_ids populated for narrative agent.

    Pins ``rag_enabled=False`` so the existing single-shot assertions (which
    script ``wrapper.complete``) keep exercising the retained single-shot path
    after Story 233b flips the live default to the multi-turn RAG loop. The RAG
    path has its own dedicated tests (``TestNarrativeAgentRagWiring``).
    """
    config = load_config()
    config.data_pipeline.market_ids = ["market_a", "market_b"]
    config.narrative_agent.loop_interval_sec = 1  # Fast loop for tests
    config.narrative_agent.signal_ttl_sec = 10
    config.narrative_agent.rag_enabled = False
    return config


@pytest.fixture
def mock_wrapper_success():
    """OpenRouter wrapper that returns a valid sentiment response."""
    wrapper = MagicMock()
    wrapper.complete.return_value = ("BIAS:YES CONFIDENCE:0.72", 0.0001, False)
    return wrapper


@pytest.fixture
def mock_wrapper_fallback():
    """OpenRouter wrapper that returns fallback."""
    wrapper = MagicMock()
    wrapper.complete.return_value = (None, 0.0, True)
    return wrapper


class TestNarrativeAgentLifecycle:
    """Test agent initialization, run_cycle, and cleanup."""

    def test_agent_initializes(self, config_with_markets, redis_client, mock_wrapper_success):
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        assert agent._wrapper is mock_wrapper_success
        assert isinstance(agent._social_search, StubSocialSearch)

    def test_agent_creates_wrapper_if_not_injected(self, config_with_markets, redis_client):
        """Wrapper created in _initialize if not provided."""
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
        )
        # _initialize will create wrapper (may fail without API key but no crash)
        agent._initialize()
        assert agent._wrapper is not None

    def test_agent_name_is_narrative(self, config_with_markets, redis_client, mock_wrapper_success):
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        assert agent.name == "narrative"

    def test_cleanup_is_noop(self, config_with_markets, redis_client, mock_wrapper_success):
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        # Should not raise
        agent._cleanup()


class TestNarrativeAgentRunCycle:
    """Test run_cycle writes signals to Redis."""

    def test_writes_signal_for_each_market(
        self, config_with_markets, redis_client, redis_ops, mock_wrapper_success
    ):
        """AC-01: Agent writes signal:narrative:{market_id} for each configured market."""
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        agent.run_cycle()

        for mid in ["market_a", "market_b"]:
            sig = read_narrative_signal(redis_ops, mid)
            assert sig is not None, f"No signal for {mid}"
            assert sig.market_id == mid
            assert sig.bias == BIAS_YES
            assert sig.confidence == 0.72

    def test_signal_has_ttl(
        self, config_with_markets, redis_client, redis_ops, fake_redis, mock_wrapper_success
    ):
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        agent.run_cycle()

        key = signal_narrative("market_a")
        ttl = fake_redis.ttl(key)
        assert 0 < ttl <= config_with_markets.narrative_agent.signal_ttl_sec

    def test_fallback_writes_neutral_signal(
        self, config_with_markets, redis_client, redis_ops, mock_wrapper_fallback
    ):
        """AC-03: OpenRouter fallback -> neutral bias, confidence 0."""
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_fallback,
        )
        agent._initialize()
        agent.run_cycle()

        sig = read_narrative_signal(redis_ops, "market_a")
        assert sig is not None
        assert sig.bias == BIAS_NEUTRAL
        assert sig.confidence == 0.0
        assert sig.from_fallback is True
        assert sig.source == SOURCE_FALLBACK

    def test_per_market_error_does_not_crash(
        self, config_with_markets, redis_client, redis_ops
    ):
        """FR-05 / Edge case #3: error in one market doesn't stop others."""
        call_count = 0

        def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise RuntimeError("OpenRouter exploded")
            return ("BIAS:NO CONFIDENCE:0.60", 0.0001, False)

        wrapper = MagicMock()
        wrapper.complete.side_effect = side_effect

        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=wrapper,
        )
        agent._initialize()
        agent.run_cycle()  # Should not raise

        # Second market should still have been processed
        sig = read_narrative_signal(redis_ops, "market_b")
        assert sig is not None
        assert sig.bias == "NO"

    def test_disabled_agent_skips_cycle(
        self, config_with_markets, redis_client, redis_ops, mock_wrapper_success
    ):
        """AC-04 related: disabled agent does nothing."""
        config_with_markets.narrative_agent.enabled = False
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        agent.run_cycle()

        sig = read_narrative_signal(redis_ops, "market_a")
        assert sig is None  # No signal written
        mock_wrapper_success.complete.assert_not_called()

    def test_no_markets_skips_gracefully(
        self, redis_client, mock_wrapper_success
    ):
        config = load_config()
        config.data_pipeline.market_ids = []  # No markets
        agent = NarrativeDetectionAgent(
            config=config,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        agent.run_cycle()  # Should not raise
        mock_wrapper_success.complete.assert_not_called()


class TestNarrativeAgentMarketContext:
    """Test market context building from Redis."""

    def test_reads_odds_from_redis(
        self, config_with_markets, redis_client, redis_ops, mock_wrapper_success
    ):
        # Write mock odds to Redis
        redis_ops.hash_set(market_odds("market_a"), {"yes_price": "0.65", "no_price": "0.35"})

        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        agent.run_cycle()

        # Verify wrapper was called (and odds were read)
        call_args = mock_wrapper_success.complete.call_args_list[0]
        messages = call_args.kwargs.get("messages") or call_args.args[1]
        user_msg = messages[1]["content"]
        assert "0.65" in user_msg

    def test_reads_liquidity_from_redis(
        self, config_with_markets, redis_client, redis_ops, mock_wrapper_success
    ):
        liq_data = json.dumps({"available_liquidity_usd": 15000.0})
        redis_ops.string_set(market_liquidity("market_a"), liq_data)

        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        agent.run_cycle()

        call_args = mock_wrapper_success.complete.call_args_list[0]
        messages = call_args.kwargs.get("messages") or call_args.args[1]
        user_msg = messages[1]["content"]
        assert "15000" in user_msg

    def test_missing_market_data_uses_unknown(
        self, config_with_markets, redis_client, redis_ops, mock_wrapper_success
    ):
        """No market data in Redis -> context uses 'unknown'."""
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        agent.run_cycle()

        call_args = mock_wrapper_success.complete.call_args_list[0]
        messages = call_args.kwargs.get("messages") or call_args.args[1]
        user_msg = messages[1]["content"]
        assert "unknown" in user_msg


class TestNarrativeAgentTimerLoop:
    """Test the custom _run_loop with narrative interval."""

    def test_run_loop_uses_narrative_interval(
        self, config_with_markets, redis_client, mock_wrapper_success
    ):
        """Verify agent uses loop_interval_sec (not system cycle_interval_sec)."""
        config_with_markets.narrative_agent.loop_interval_sec = 1
        config_with_markets.system.cycle_interval_sec = 300  # 5 min

        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()
        agent._status = agent.status  # Already INIT

        cycles = []
        original_run_cycle = agent.run_cycle

        def counting_run_cycle():
            cycles.append(time.time())
            original_run_cycle()
            if len(cycles) >= 2:
                agent._running = False
                agent._shutdown_event.set()

        agent.run_cycle = counting_run_cycle
        agent._running = True

        # Run in background thread
        t = threading.Thread(target=agent._run_loop, daemon=True)
        t.start()
        t.join(timeout=5)

        assert len(cycles) >= 2
        # Interval should be ~1s (narrative), not ~300s (system)
        delta = cycles[1] - cycles[0]
        assert delta < 5, f"Loop interval was {delta}s, expected ~1s"

    def test_not_on_critical_path(self, config_with_markets, redis_client, mock_wrapper_success):
        """Gate 4: Narrative agent does not subscribe to sync cycle events.

        Verify the agent class does not have any cycle:data_ready subscription.
        The _run_loop is self-timed, not event-driven from the sync pipeline.
        """
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        # BaseAgent._run_loop uses self._shutdown_event and self._running
        # NarrativeDetectionAgent overrides _run_loop with its own timer
        # No pub/sub subscription to cycle events
        assert not hasattr(agent, "_cycle_subscription")
        assert not hasattr(agent, "_sync_handler")

    def test_writes_signal_within_latency_budget(
        self, config_with_markets, redis_client, redis_ops, mock_wrapper_success
    ):
        """AC-01: signal written within 5000ms and not on critical path."""
        agent = NarrativeDetectionAgent(
            config=config_with_markets,
            redis_client=redis_client,
            openrouter_wrapper=mock_wrapper_success,
        )
        agent._initialize()

        start = time.time()
        agent.run_cycle()
        elapsed_ms = (time.time() - start) * 1000

        sig = read_narrative_signal(redis_ops, "market_a")
        assert sig is not None
        assert elapsed_ms < 5000, f"Cycle took {elapsed_ms:.0f}ms, budget is 5000ms"


class TestNarrativeAgentRagWiring:
    """Story 233b: _analyze_market branches on rag_enabled and writes the
    cost-per-decision metric (best-effort, failure-isolated)."""

    @pytest.fixture
    def rag_config(self):
        config = load_config()
        config.data_pipeline.market_ids = ["market_a"]
        config.narrative_agent.loop_interval_sec = 1
        config.narrative_agent.signal_ttl_sec = 10
        config.narrative_agent.rag_enabled = True
        config.narrative_agent.rag_max_turns = 3
        return config

    def _rag_wrapper(self, content="BIAS:YES CONFIDENCE:0.72", cost=0.0007):
        wrapper = MagicMock()
        wrapper.complete_with_tools.return_value = (
            {"role": "assistant", "content": content},
            cost,
            False,
        )
        return wrapper

    def test_rag_enabled_true_uses_tool_loop(self, rag_config, redis_client, redis_ops):
        wrapper = self._rag_wrapper()
        agent = NarrativeDetectionAgent(
            config=rag_config, redis_client=redis_client, openrouter_wrapper=wrapper
        )
        agent._initialize()
        agent.run_cycle()

        wrapper.complete_with_tools.assert_called_once()
        wrapper.complete.assert_not_called()
        sig = read_narrative_signal(redis_ops, "market_a")
        assert sig is not None
        assert sig.bias == BIAS_YES
        assert sig.confidence == 0.72
        assert sig.source == SOURCE_LLM

    def test_rag_enabled_false_uses_single_shot(self, rag_config, redis_client, redis_ops):
        rag_config.narrative_agent.rag_enabled = False
        wrapper = MagicMock()
        wrapper.complete.return_value = ("BIAS:NO CONFIDENCE:0.61", 0.0001, False)
        agent = NarrativeDetectionAgent(
            config=rag_config, redis_client=redis_client, openrouter_wrapper=wrapper
        )
        agent._initialize()
        agent.run_cycle()

        wrapper.complete.assert_called_once()
        wrapper.complete_with_tools.assert_not_called()
        sig = read_narrative_signal(redis_ops, "market_a")
        assert sig is not None
        assert sig.bias == BIAS_NEUTRAL or sig.bias == "NO"

    def test_cost_metric_written_on_rag_path(self, rag_config, redis_client, redis_ops):
        from redis_layer.keys import system_metrics_llm_cost_per_decision

        wrapper = self._rag_wrapper(cost=0.0009)
        agent = NarrativeDetectionAgent(
            config=rag_config, redis_client=redis_client, openrouter_wrapper=wrapper
        )
        agent._initialize()
        agent.run_cycle()

        metric = redis_ops.hash_get(system_metrics_llm_cost_per_decision())
        assert metric.get("last_market_id") == "market_a"
        assert float(metric["last_cost_usd"]) == pytest.approx(0.0009)
        assert int(metric["decisions"]) >= 1

    def test_cost_metric_write_is_failure_isolated(
        self, rag_config, redis_client, redis_ops
    ):
        """A failing cost-metric write must NOT break the narrative signal write."""
        wrapper = self._rag_wrapper()
        agent = NarrativeDetectionAgent(
            config=rag_config, redis_client=redis_client, openrouter_wrapper=wrapper
        )
        agent._initialize()

        # Make the cost-metric hash_set raise, but leave the signal write intact.
        real_hash_set = agent.redis_ops.hash_set
        from redis_layer.keys import system_metrics_llm_cost_per_decision

        cost_key = system_metrics_llm_cost_per_decision()

        def selective_hash_set(key, mapping):
            if key == cost_key:
                raise RuntimeError("redis down for cost metric")
            return real_hash_set(key, mapping)

        with patch.object(agent.redis_ops, "hash_set", side_effect=selective_hash_set):
            agent.run_cycle()  # must not raise

        sig = read_narrative_signal(redis_ops, "market_a")
        assert sig is not None
        assert sig.bias == BIAS_YES
