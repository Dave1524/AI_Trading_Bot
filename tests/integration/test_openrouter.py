"""Integration tests for OpenRouter wrapper.

Uses mocked HTTP. Optional real OpenRouter call if POLYSCALPER_OPENROUTER_API_KEY set
(skip with pytest.mark.skipif when absent).
"""

import os
import pytest
from unittest.mock import patch, MagicMock

from config.loader import load_config
from openrouter.wrapper import OpenRouterWrapper


class TestOpenRouterIntegration:
    """Integration tests with mocked OpenRouter API."""

    @patch("openrouter.client.requests.post")
    def test_openrouter_responds_cost_logged(self, mock_post):
        """OpenRouter responds, cost is logged, response parsed."""
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "Market regime: ranging"}}],
                "usage": {
                    "prompt_tokens": 50,
                    "completion_tokens": 20,
                    "cost": 0.0025,
                },
            },
        )
        config = load_config()
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            content, cost, from_fallback = wrapper.complete(
                task_type="regime_detection",
                messages=[{"role": "user", "content": "What is the current market regime?"}],
            )
        assert content == "Market regime: ranging"
        assert cost == 0.0025
        assert from_fallback is False
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args[1]
        assert call_kwargs["json"]["model"] == "anthropic/claude-3.5-sonnet"

    @patch("openrouter.client.requests.post")
    def test_daily_cap_enforced(self, mock_post):
        """When daily spend reaches cap, next call returns fallback."""
        mock_post.return_value = MagicMock(
            status_code=200,
            json=lambda: {
                "choices": [{"message": {"content": "OK"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2, "cost": 0.0005},
            },
        )
        config = load_config()
        # Story 226 Step 4: sentiment -> narrative feature; cap the narrative
        # budget below per-call cost so the second sentiment call falls back
        # while the (untouched, full) "default" budget proves feature routing.
        config.llm.llm_daily_spend_caps["narrative"] = 0.0003  # cap below cost per call
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            content1, cost1, fallback1 = wrapper.complete(
                task_type="sentiment",
                messages=[{"role": "user", "content": "hi"}],
            )
            content2, cost2, fallback2 = wrapper.complete(
                task_type="sentiment",
                messages=[{"role": "user", "content": "hi again"}],
            )
        assert content1 == "OK"
        assert cost1 == 0.0005
        assert fallback1 is False
        assert content2 is None
        assert cost2 == 0.0
        assert fallback2 is True
        assert mock_post.call_count == 1

    @patch("openrouter.client.requests.post")
    def test_timeout_returns_fallback_no_block(self, mock_post):
        """OpenRouter timeout returns fallback; caller not blocked."""
        import requests
        mock_post.side_effect = requests.Timeout("Connection timed out")
        config = load_config()
        wrapper = OpenRouterWrapper(config)
        with patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"}):
            content, cost, from_fallback = wrapper.complete(
                task_type="sentiment",
                messages=[{"role": "user", "content": "hi"}],
            )
        assert content is None
        assert cost == 0.0
        assert from_fallback is True
