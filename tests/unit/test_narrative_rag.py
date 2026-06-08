"""Unit tests for the bounded RAG tool-use loop (Story 233b / AGT-08).

Drives a stubbed ``OpenRouterWrapper.complete_with_tools`` through every branch of
the neutral-fallback matrix (cap, timeout, turn-limit, parse-failure), the happy
tool->final path, schema-identity vs the single-shot ``analyze_sentiment``, and the
summed per-turn cost.
"""

import time
from unittest.mock import MagicMock

import pytest

from config.schema import NarrativeAgentConfig
from contracts.narrative_signal import (
    BIAS_NEUTRAL,
    BIAS_YES,
    SOURCE_FALLBACK,
    SOURCE_LLM,
)
from narrative.rag import analyze_with_tools
from narrative.sentiment import analyze_sentiment
from narrative.social_search import SocialPost, SocialSearchInterface


class StubSocialSearch(SocialSearchInterface):
    """Records calls so tests can assert fetch_news dispatched through it."""

    def __init__(self, posts: list[SocialPost] | None = None) -> None:
        self.posts = posts or []
        self.calls: list[tuple[list[str], str]] = []

    def search(self, keywords: list[str], market_id: str) -> list[SocialPost]:
        self.calls.append((keywords, market_id))
        return self.posts

    def is_available(self) -> bool:
        return True


def _config(**overrides) -> NarrativeAgentConfig:
    defaults = {
        "loop_interval_sec": 30,
        "max_analysis_latency_ms": 5000,
        "default_fusion_weight": 0.0,
        "sentiment_max_tokens": 150,
        "sentiment_temperature": 0.3,
        "signal_ttl_sec": 90,
        "enabled": True,
        "rag_enabled": True,
        "rag_max_turns": 3,
    }
    defaults.update(overrides)
    return NarrativeAgentConfig(**defaults)


def _context_reader(market_id: str) -> dict:
    return {"odds": "0.55", "liquidity_usd": "12000", "price_trend": "unknown"}


def _tool_msg(name: str = "get_market_context", arguments: str = "{}", call_id: str = "c1") -> dict:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}
        ],
    }


def _final_msg(content: str = "BIAS:YES CONFIDENCE:0.72") -> dict:
    return {"role": "assistant", "content": content}


def _wrapper(side_effect) -> MagicMock:
    w = MagicMock()
    w.complete_with_tools.side_effect = side_effect
    return w


# --- AC #1, #7a: tool turn then final answer ---------------------------------


def test_tool_turn_then_final_answer():
    wrapper = _wrapper([
        (_tool_msg(), 0.001, False),
        (_final_msg("BIAS:YES CONFIDENCE:0.72"), 0.002, False),
    ])
    social = StubSocialSearch()
    seen: list[str] = []

    def spy_reader(mid: str) -> dict:
        seen.append(mid)
        return _context_reader(mid)

    signal, cost = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(),
        social_search=social,
        context_reader=spy_reader,
    )

    assert signal.bias == BIAS_YES
    assert signal.confidence == 0.72
    assert signal.source == SOURCE_LLM
    assert signal.from_fallback is False
    # context_reader shared by prompt build + get_market_context tool
    assert "m1" in seen
    assert wrapper.complete_with_tools.call_count == 2
    # Second call carries the tool result fed back as a tool message.
    second_messages = wrapper.complete_with_tools.call_args_list[1].args[1]
    assert any(m.get("role") == "tool" for m in second_messages)


def test_fetch_news_tool_dispatches_through_social_search():
    wrapper = _wrapper([
        (_tool_msg(name="fetch_news", arguments='{"keywords": ["btc"]}'), 0.001, False),
        (_final_msg(), 0.001, False),
    ])
    social = StubSocialSearch()

    analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(),
        social_search=social,
        context_reader=_context_reader,
    )

    assert social.calls == [(["btc"], "m1")]


# --- AC #2, #7b: max-turns exhaustion -> neutral -----------------------------


def test_max_turns_exhaustion_returns_neutral():
    # Every turn returns a tool call; the loop never receives a final answer.
    wrapper = _wrapper([(_tool_msg(), 0.001, False)] * 5)

    signal, cost = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(rag_max_turns=3),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )

    assert signal.bias == BIAS_NEUTRAL
    assert signal.from_fallback is True
    assert signal.source == SOURCE_FALLBACK
    assert signal.summary == "rag_turn_limit"
    assert wrapper.complete_with_tools.call_count == 3


# --- AC #2, #7c: cap mid-loop -> neutral -------------------------------------


def test_cap_mid_loop_returns_neutral():
    wrapper = _wrapper([
        (_tool_msg(), 0.001, False),
        (None, 0.0, True),           # cap short-circuit
        (_final_msg(), 0.002, False),  # must never be reached
    ])

    signal, cost = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )

    assert signal.bias == BIAS_NEUTRAL
    assert signal.from_fallback is True
    assert signal.source == SOURCE_FALLBACK
    assert signal.summary == "openrouter_fallback"
    # Stopped at the cap turn — third scripted turn never consumed.
    assert wrapper.complete_with_tools.call_count == 2


# --- AC #2, #7d: timeout -> neutral ------------------------------------------


def test_timeout_returns_neutral():
    def slow(*args, **kwargs):
        time.sleep(0.01)
        return (_tool_msg(), 0.001, False)

    wrapper = MagicMock()
    wrapper.complete_with_tools.side_effect = slow

    signal, cost = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(max_analysis_latency_ms=1),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )

    assert signal.bias == BIAS_NEUTRAL
    assert signal.from_fallback is True
    assert signal.source == SOURCE_FALLBACK
    assert "latency" in signal.summary


# --- AC #2: parse-failure outcome is neutral (NOT a fallback signal) ----------


def test_parse_failure_outcome_is_neutral():
    wrapper = _wrapper([(_final_msg("totally unparseable prose"), 0.001, False)])

    signal, cost = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )

    assert signal.bias == BIAS_NEUTRAL
    assert signal.confidence == 0.0
    # Matches single-shot malformed behaviour — the frozen schema.
    assert signal.source == SOURCE_LLM
    assert signal.from_fallback is False


# --- AC #3, #7e: output schema identical to single-shot ----------------------


def test_output_schema_identical_to_single_shot():
    content = "BIAS:YES CONFIDENCE:0.72"
    rag_wrapper = _wrapper([(_final_msg(content), 0.002, False)])
    rag_signal, _ = analyze_with_tools(
        "m1",
        wrapper=rag_wrapper,
        config=_config(),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )

    single_wrapper = MagicMock()
    single_wrapper.complete.return_value = (content, 0.002, False)
    single_signal = analyze_sentiment("m1", {}, single_wrapper, _config())

    assert rag_signal.market_id == single_signal.market_id
    assert rag_signal.bias == single_signal.bias
    assert rag_signal.confidence == single_signal.confidence
    assert rag_signal.source == single_signal.source
    assert rag_signal.from_fallback == single_signal.from_fallback
    assert rag_signal.summary == single_signal.summary
    # timestamp differs (each captures its own now); not asserted equal.


# --- AC #7f: returned cost is sum of per-turn costs --------------------------


def test_returned_cost_is_sum_of_per_turn_costs():
    wrapper = _wrapper([
        (_tool_msg(), 0.001, False),
        (_final_msg(), 0.002, False),
    ])
    _, cost = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )
    assert cost == pytest.approx(0.003)


def test_cost_sum_includes_zero_cap_turn():
    wrapper = _wrapper([
        (_tool_msg(), 0.001, False),
        (None, 0.0, True),
    ])
    _, cost = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )
    assert cost == pytest.approx(0.001)


# --- decision_id correlation (mirrors analyze_sentiment, Story 227) -----------


def test_decision_id_reconstructable_from_signal_timestamp():
    wrapper = _wrapper([(_final_msg(), 0.001, False)])
    signal, _ = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )
    minted = wrapper.complete_with_tools.call_args.kwargs["decision_id"]
    assert minted == f"narrative:m1:{int(signal.timestamp * 1000)}"
    assert wrapper.complete_with_tools.call_args.kwargs["feature"] == "narrative"


def test_wrapper_called_with_sentiment_task_and_config_params():
    wrapper = _wrapper([(_final_msg(), 0.001, False)])
    analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(sentiment_max_tokens=200, sentiment_temperature=0.5),
        social_search=StubSocialSearch(),
        context_reader=_context_reader,
    )
    call = wrapper.complete_with_tools.call_args
    assert call.args[0] == "sentiment"
    assert call.kwargs["max_tokens"] == 200
    assert call.kwargs["temperature"] == 0.5
    assert call.kwargs["tools"]  # tool definitions passed


# --- LSP: malformed tool arguments degrade gracefully ------------------------


def test_malformed_tool_arguments_do_not_raise():
    # arguments is not valid JSON -> _parse_arguments falls back to {} -> tool runs.
    wrapper = _wrapper([
        (_tool_msg(name="fetch_news", arguments="not-json"), 0.001, False),
        (_final_msg(), 0.001, False),
    ])
    social = StubSocialSearch()
    signal, _ = analyze_with_tools(
        "m1",
        wrapper=wrapper,
        config=_config(),
        social_search=social,
        context_reader=_context_reader,
    )
    assert signal.bias == BIAS_YES
    # empty keywords passed through after {} fallback
    assert social.calls == [([], "m1")]
