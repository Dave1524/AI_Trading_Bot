"""Unit tests for OpenRouter wrapper."""

import os
import pytest
from unittest.mock import patch, MagicMock
import requests

from config.loader import load_config
from config.schema import GlobalConfig, LLMConfig
from openrouter.wrapper import OpenRouterWrapper


@pytest.fixture
def config():
    return load_config()


class TestOpenRouterWrapper:
    @patch("openrouter.wrapper.OpenRouterClient")
    def test_timeout_returns_fallback(self, mock_client_cls, config):
        mock_client = MagicMock()
        mock_client.complete.side_effect = requests.Timeout("timed out")
        mock_client_cls.return_value = mock_client
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            content, cost, from_fallback = wrapper.complete(
                task_type="sentiment",
                messages=[{"role": "user", "content": "hi"}],
            )
        assert content is None
        assert cost == 0.0
        assert from_fallback is True

    @patch("openrouter.client.requests.post")
    def test_cap_reached_returns_fallback(self, mock_post, config):
        # Story 226 Step 4: every per-feature cap is zeroed, so the
        # sentiment->narrative cap-check blocks the call before any HTTP.
        config.llm.llm_daily_spend_caps = {
            "narrative": 0.0,
            "regime_bias": 0.0,
            "attribution": 0.0,
            "filter": 0.0,
            "default": 0.0,
        }
        wrapper = OpenRouterWrapper(config)
        content, cost, from_fallback = wrapper.complete(
            task_type="sentiment",
            messages=[{"role": "user", "content": "hi"}],
        )
        assert content is None
        assert cost == 0.0
        assert from_fallback is True
        mock_post.assert_not_called()

    @patch("openrouter.client.requests.post")
    def test_success_returns_content_and_cost(self, mock_post, config):
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "Hello world"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001},
            },
        )
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            content, cost, from_fallback = wrapper.complete(
                task_type="regime_detection",
                messages=[{"role": "user", "content": "Analyze regime"}],
            )
        assert content == "Hello world"
        assert cost == 0.001
        assert from_fallback is False
        # Verify regime_detection uses sonnet model
        call_kwargs = mock_post.call_args[1]
        body = call_kwargs["json"]
        assert body["model"] == "anthropic/claude-3.5-sonnet"

    @patch("openrouter.client.requests.post")
    def test_success_records_into_feature_bucket(self, mock_post, config):
        # Story 226 Step 4: a successful sentiment call spends from the
        # "narrative" bucket (sentiment -> narrative), leaving "default" at 0.
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "OK"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2, "cost": 0.0007},
            },
        )
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            wrapper.complete(
                task_type="sentiment",
                messages=[{"role": "user", "content": "hi"}],
            )
        tracker = wrapper._spend_tracker
        assert tracker.get_daily_spend("narrative") == pytest.approx(0.0007)
        assert tracker.get_daily_spend("default") == 0.0

    @patch("openrouter.client.requests.post")
    def test_sentiment_uses_haiku_model(self, mock_post, config):
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "OK"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2, "cost": 0.0001},
            },
        )
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            wrapper.complete(
                task_type="sentiment",
                messages=[{"role": "user", "content": "hi"}],
            )
        body = mock_post.call_args[1]["json"]
        assert body["model"] == "anthropic/claude-3-haiku"

    @patch("openrouter.client.requests.post")
    def test_missing_api_key_returns_fallback(self, mock_post, config):
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {}, clear=False):
            if "POLYSCALPER_OPENROUTER_API_KEY" in os.environ:
                del os.environ["POLYSCALPER_OPENROUTER_API_KEY"]
            content, cost, from_fallback = wrapper.complete(
                task_type="sentiment",
                messages=[{"role": "user", "content": "hi"}],
            )
        assert content is None
        assert cost == 0.0
        assert from_fallback is True
        mock_post.assert_not_called()
