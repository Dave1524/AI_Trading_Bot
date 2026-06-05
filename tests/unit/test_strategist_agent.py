"""Unit tests for StrategistAgent's OpenRouter call contract.

Regression guard for the latent bug where the strategist called
``complete(system_prompt=..., user_prompt=...)`` expecting a dict, while the real
``OpenRouterWrapper.complete(task_type, messages, ...)`` takes a ``messages`` list and
returns a 3-tuple ``(content, cost_usd, from_fallback)``. The bug was dormant only
because the agent is normally constructed with ``openrouter_wrapper=None``.
"""

import json
import time

import pytest

from agents.strategist_agent import StrategistAgent
from config.schema import GlobalConfig
from redis_layer.keys import strategist_overrides


class FakeWrapper:
    """Fake OpenRouterWrapper faithful to the real complete() contract.

    Signature mirrors src/openrouter/wrapper.py: ``complete(task_type, messages, ...)``
    returning ``(content, cost_usd, from_fallback)``. If the agent regressed to the old
    ``system_prompt=/user_prompt=`` call, ``messages`` would be missing and this raises
    TypeError (swallowed by run_cycle) — leaving ``calls`` empty, which the tests catch.
    """

    def __init__(self, content="[]", cost_usd=0.001, from_fallback=False):
        self._content = content
        self._cost_usd = cost_usd
        self._from_fallback = from_fallback
        self.calls = []

    def complete(self, task_type, messages, **kwargs):
        self.calls.append({"task_type": task_type, "messages": messages, "kwargs": kwargs})
        return self._content, self._cost_usd, self._from_fallback


def _regular_agent(redis_client, wrapper):
    """StrategistAgent forced onto the regular (non-major) review path."""
    agent = StrategistAgent(GlobalConfig(), redis_client, openrouter_wrapper=wrapper)
    agent._last_major_review = time.time()  # suppress the 6h major review
    return agent


class TestStrategistCompleteContract:
    def test_calls_complete_with_task_type_and_messages(self, redis_client):
        wrapper = FakeWrapper("[]")
        _regular_agent(redis_client, wrapper).run_cycle()

        assert len(wrapper.calls) == 1
        call = wrapper.calls[0]
        assert call["task_type"] == "strategy_review"

        roles = [m["role"] for m in call["messages"]]
        assert roles == ["system", "user"]
        assert all(m.get("content") for m in call["messages"])

        # The legacy contract must not reappear.
        assert "system_prompt" not in call["kwargs"]
        assert "user_prompt" not in call["kwargs"]

    def test_applies_parsed_decision_from_text_response(self, redis_client, redis_ops):
        response = json.dumps([{
            "parameter_path": "risk.min_confidence_threshold",
            "old_value": "0.58",
            "new_value": "0.62",
            "reason": "Increasing selectivity",
        }])
        _regular_agent(redis_client, FakeWrapper(response)).run_cycle()

        raw = redis_ops.string_get(strategist_overrides())
        assert raw is not None
        assert json.loads(raw)["risk.min_confidence_threshold"] == "0.62"

    def test_fallback_applies_no_override(self, redis_client, redis_ops):
        # from_fallback=True -> content None; failure-safe = no overrides applied.
        wrapper = FakeWrapper(content=None, cost_usd=0.0, from_fallback=True)
        _regular_agent(redis_client, wrapper).run_cycle()

        assert len(wrapper.calls) == 1
        raw = redis_ops.string_get(strategist_overrides())
        assert raw is None or json.loads(raw) == {}
