"""Unit tests for OpenRouter HTTP client."""

import os
import pytest
from unittest.mock import patch, MagicMock
import requests

from config.schema import LLMConfig
from openrouter.client import OpenRouterClient


class TestOpenRouterClient:
    def test_missing_api_key_raises(self):
        cfg = LLMConfig(openrouter_base_url="https://api.example.com/v1")
        client = OpenRouterClient(cfg)
        with patch.dict(os.environ, {}, clear=False):
            if "POLYSCALPER_OPENROUTER_API_KEY" in os.environ:
                del os.environ["POLYSCALPER_OPENROUTER_API_KEY"]
            with pytest.raises(ValueError, match="POLYSCALPER_OPENROUTER_API_KEY"):
                client.complete(
                    model_id="anthropic/claude-3-haiku",
                    messages=[{"role": "user", "content": "hi"}],
                )

    @patch("openrouter.client.requests.post")
    def test_success_returns_content_and_cost(self, mock_post):
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "Hello"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001},
            },
        )
        cfg = LLMConfig(
            openrouter_base_url="https://api.example.com/v1",
            llm_timeout_sec=3,
        )
        client = OpenRouterClient(cfg)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            content, cost = client.complete(
                model_id="anthropic/claude-3-haiku",
                messages=[{"role": "user", "content": "hi"}],
            )
        assert content == "Hello"
        assert cost == 0.001
        mock_post.assert_called_once()
        assert mock_post.call_args[1]["timeout"] == 3
        assert "Authorization" in mock_post.call_args[1]["headers"]
        assert "Bearer sk-test" in mock_post.call_args[1]["headers"]["Authorization"]

    @patch("openrouter.client.requests.post")
    def test_extract_cost_from_token_estimate_when_no_cost_field(self, mock_post):
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "Hi"}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
            },
        )
        cfg = LLMConfig(
            openrouter_base_url="https://api.example.com/v1",
        )
        client = OpenRouterClient(cfg)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            _, cost = client.complete(
                model_id="anthropic/claude-3-haiku",
                messages=[{"role": "user", "content": "hi"}],
            )
        assert cost > 0
        assert cost == pytest.approx(1500 / 1000.0 * 0.0001, rel=1e-5)

    @patch("openrouter.client.requests.post")
    def test_timeout_raises(self, mock_post):
        mock_post.side_effect = requests.Timeout("Connection timed out")
        cfg = LLMConfig(openrouter_base_url="https://api.example.com/v1")
        client = OpenRouterClient(cfg)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            with pytest.raises(requests.Timeout):
                client.complete(
                    model_id="anthropic/claude-3-haiku",
                    messages=[{"role": "user", "content": "hi"}],
                )

    @patch("openrouter.client.requests.post")
    def test_5xx_raises_http_error(self, mock_post):
        resp = MagicMock()
        resp.status_code = 503
        resp.raise_for_status.side_effect = requests.HTTPError("503 Service Unavailable")
        resp.json.return_value = {}
        mock_post.return_value = resp
        cfg = LLMConfig(openrouter_base_url="https://api.example.com/v1")
        client = OpenRouterClient(cfg)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            with pytest.raises(requests.HTTPError):
                client.complete(
                    model_id="anthropic/claude-3-haiku",
                    messages=[{"role": "user", "content": "hi"}],
                )
