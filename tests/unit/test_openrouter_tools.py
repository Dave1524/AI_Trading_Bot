"""Unit tests for Story 233a: OpenRouter tool-calling primitive + tool registry.

Covers four units:
  1. OpenRouterClient.complete_with_tools  (HTTP body/parse)
  2. OpenRouterWrapper.complete_with_tools  (cap/retry/spend facade)
  3. narrative.tools.{build_tool_definitions, execute_tool}  (pure dispatch)
  4. redis_layer.keys.system_metrics_llm_cost_per_decision  (key registry)

HTTP is monkeypatched at openrouter.client.requests.post, exactly as
test_openrouter_client.py does. No real network, no real Redis.
"""

import json
import os
from unittest.mock import MagicMock, patch

import pytest
import requests

from config.loader import load_config
from config.schema import LLMConfig
from openrouter.client import OpenRouterClient
from openrouter.wrapper import OpenRouterWrapper
from narrative.social_search import SocialPost, SocialSearchInterface, StubSocialSearch
from narrative.tools import build_tool_definitions, execute_tool


@pytest.fixture
def config():
    return load_config()


# --------------------------------------------------------------------------- #
# 1. Client primitive — complete_with_tools (AC-1)
# --------------------------------------------------------------------------- #
class TestClientCompleteWithTools:
    @patch("openrouter.client.requests.post")
    def test_request_body_carries_tools_and_tool_choice(self, mock_post):
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "fetch_news",
                                        "arguments": '{"keywords":["btc"]}',
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"cost": 0.002},
            },
        )
        cfg = LLMConfig(
            openrouter_base_url="https://api.example.com/v1",
            llm_timeout_sec=3,
        )
        client = OpenRouterClient(cfg)
        tools = build_tool_definitions()
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            client.complete_with_tools(
                model_id="anthropic/claude-3-haiku",
                messages=[{"role": "user", "content": "hi"}],
                tools=tools,
            )
        body = mock_post.call_args[1]["json"]
        assert body["tools"] == tools
        assert body["tool_choice"] == "auto"
        # Parity with the existing client test: timeout + auth header set.
        assert mock_post.call_args[1]["timeout"] == 3
        assert "Bearer sk-test" in mock_post.call_args[1]["headers"]["Authorization"]

    @patch("openrouter.client.requests.post")
    def test_tool_calls_surfaced_from_response(self, mock_post):
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "fetch_news",
                                        "arguments": '{"keywords":["btc"]}',
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"cost": 0.002},
            },
        )
        cfg = LLMConfig(openrouter_base_url="https://api.example.com/v1")
        client = OpenRouterClient(cfg)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            msg, cost = client.complete_with_tools(
                model_id="anthropic/claude-3-haiku",
                messages=[{"role": "user", "content": "hi"}],
                tools=build_tool_definitions(),
            )
        assert msg["tool_calls"][0]["function"]["name"] == "fetch_news"
        assert cost == 0.002

    @patch("openrouter.client.requests.post")
    def test_empty_choices_returns_assistant_stub(self, mock_post):
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {"choices": [], "usage": {}},
        )
        cfg = LLMConfig(openrouter_base_url="https://api.example.com/v1")
        client = OpenRouterClient(cfg)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            msg, cost = client.complete_with_tools(
                model_id="anthropic/claude-3-haiku",
                messages=[{"role": "user", "content": "hi"}],
                tools=build_tool_definitions(),
            )
        assert msg == {"role": "assistant", "content": ""}
        assert cost == 0.0


# --------------------------------------------------------------------------- #
# 2. Wrapper facade — complete_with_tools (AC-2)
# --------------------------------------------------------------------------- #
class TestWrapperCompleteWithTools:
    @patch("openrouter.client.requests.post")
    def test_cap_short_circuits_no_http_call(self, mock_post, config):
        # sentiment -> narrative budget; zero every per-feature cap so the
        # is_at_cap guard blocks before any HTTP (wrapper.py:76 parity).
        config.llm.llm_daily_spend_caps = {
            "narrative": 0.0,
            "regime_bias": 0.0,
            "attribution": 0.0,
            "filter": 0.0,
            "default": 0.0,
        }
        wrapper = OpenRouterWrapper(config)
        msg, cost, from_fallback = wrapper.complete_with_tools(
            "sentiment",
            [{"role": "user", "content": "hi"}],
            tools=build_tool_definitions(),
        )
        assert msg is None
        assert cost == 0.0
        assert from_fallback is True
        mock_post.assert_not_called()

    @patch("openrouter.client.requests.post")
    def test_success_returns_message_cost_no_fallback(self, mock_post, config):
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "fetch_news",
                                        "arguments": '{"keywords":["btc"]}',
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"cost": 0.0007},
            },
        )
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            msg, cost, from_fallback = wrapper.complete_with_tools(
                "sentiment",
                [{"role": "user", "content": "hi"}],
                tools=build_tool_definitions(),
            )
        assert from_fallback is False
        assert msg["tool_calls"][0]["function"]["name"] == "fetch_news"
        assert cost == 0.0007
        # sentiment spends from the "narrative" bucket.
        assert wrapper._spend_tracker.get_daily_spend("narrative") == pytest.approx(0.0007)

    @patch("openrouter.client.requests.post")
    def test_timeout_returns_fallback_tuple(self, mock_post, config):
        mock_post.side_effect = requests.Timeout("timed out")
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            msg, cost, from_fallback = wrapper.complete_with_tools(
                "sentiment",
                [{"role": "user", "content": "hi"}],
                tools=build_tool_definitions(),
            )
        assert msg is None
        assert cost == 0.0
        assert from_fallback is True

    @patch("openrouter.client.requests.post")
    def test_existing_complete_unchanged(self, mock_post, config):
        # Parity guard: if _run_with_retries was extracted, complete() must
        # still return the (content_str, cost, False) tri-shape.
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "Hello world"}}],
                "usage": {"cost": 0.001},
            },
        )
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            content, cost, from_fallback = wrapper.complete(
                "sentiment",
                [{"role": "user", "content": "hi"}],
            )
        assert content == "Hello world"
        assert cost == 0.001
        assert from_fallback is False


# --------------------------------------------------------------------------- #
# 3. Pure dispatch — tools.py (AC-3)
# --------------------------------------------------------------------------- #
class _OnePostSearch(SocialSearchInterface):
    """Fake search returning a single canned SocialPost."""

    def search(self, keywords, market_id):
        return [SocialPost(text="t", source="x", timestamp=1.0, velocity_score=0.5)]

    def is_available(self):
        return True


class TestNarrativeTools:
    def test_build_tool_definitions_shape(self):
        tools = build_tool_definitions()
        names = [t["function"]["name"] for t in tools]
        assert names == ["fetch_news", "get_market_context"]
        for t in tools:
            assert t["type"] == "function"
            assert "parameters" in t["function"]
            assert t["function"]["parameters"]["type"] == "object"
        fetch = next(t for t in tools if t["function"]["name"] == "fetch_news")
        assert fetch["function"]["parameters"]["required"] == ["keywords"]

    def test_execute_fetch_news_with_stub(self):
        result = execute_tool(
            "fetch_news",
            {"keywords": ["btc"]},
            social_search=StubSocialSearch(),
            context_reader=lambda mid: {},
            market_id="m1",
        )
        assert json.loads(result) == {"posts": []}

    def test_execute_fetch_news_serializes_posts(self):
        result = execute_tool(
            "fetch_news",
            {"keywords": ["btc"]},
            social_search=_OnePostSearch(),
            context_reader=lambda mid: {},
            market_id="m1",
        )
        post = json.loads(result)["posts"][0]
        assert post["text"] == "t"
        assert post["source"] == "x"
        assert post["timestamp"] == 1.0
        assert post["velocity_score"] == 0.5

    def test_execute_get_market_context_uses_reader(self):
        result = execute_tool(
            "get_market_context",
            {},
            social_search=StubSocialSearch(),
            context_reader=lambda mid: {"odds": 0.5, "liquidity": 9000, "market_id": mid},
            market_id="m9",
        )
        assert json.loads(result)["market_id"] == "m9"

    def test_execute_unknown_tool_returns_error_json(self):
        result = execute_tool(
            "nope",
            {},
            social_search=StubSocialSearch(),
            context_reader=lambda mid: {},
            market_id="m1",
        )
        assert json.loads(result) == {"error": "unknown tool: nope"}


# --------------------------------------------------------------------------- #
# 4. Keys round-trip (AC-4)
# --------------------------------------------------------------------------- #
def test_cost_per_decision_key_registry_roundtrip():
    from redis_layer.keys import KEY_REGISTRY, system_metrics_llm_cost_per_decision

    assert system_metrics_llm_cost_per_decision() == "system:metrics:llm_cost_per_decision"
    assert KEY_REGISTRY[system_metrics_llm_cost_per_decision()] == "hash"
