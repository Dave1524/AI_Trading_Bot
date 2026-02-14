"""Unit tests for OpenRouter task type routing."""

import pytest

from config.schema import LLMConfig
from openrouter.routing import get_model_for_task_type


class TestTaskTypeRouting:
    def test_regime_detection_returns_sonnet(self, default_config):
        model = get_model_for_task_type("regime_detection", default_config.llm)
        assert model == "anthropic/claude-3.5-sonnet"

    def test_sentiment_returns_haiku(self, default_config):
        model = get_model_for_task_type("sentiment", default_config.llm)
        assert model == "anthropic/claude-3-haiku"

    def test_reflection_returns_haiku(self, default_config):
        model = get_model_for_task_type("reflection", default_config.llm)
        assert model == "anthropic/claude-3-haiku"

    def test_unknown_task_type_returns_sentiment_model(self, default_config):
        model = get_model_for_task_type("unknown_task", default_config.llm)
        assert model == "anthropic/claude-3-haiku"

    def test_custom_mapping(self):
        cfg = LLMConfig(
            task_type_to_model={
                "regime_detection": "anthropic/claude-3-opus",
                "sentiment": "openai/gpt-4o-mini",
                "reflection": "openai/gpt-4o-mini",
            }
        )
        assert get_model_for_task_type("regime_detection", cfg) == "anthropic/claude-3-opus"
        assert get_model_for_task_type("sentiment", cfg) == "openai/gpt-4o-mini"
        assert get_model_for_task_type("unknown", cfg) == "openai/gpt-4o-mini"
