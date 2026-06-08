"""Bounded RAG tool-use loop for the NarrativeAgent (Story 233b / AGT-08).

Single public function ``analyze_with_tools`` drives a ``≤ config.rag_max_turns``
tool-calling loop over ``OpenRouterWrapper.complete_with_tools`` and returns the
SAME 7-field ``NarrativeSignal`` shape as ``sentiment.analyze_sentiment`` (LSP).

Responsibilities kept elsewhere (SRP/DIP):
  * parsing + neutral-signal minting + prompt building → ``narrative.sentiment``
    (reused VERBATIM: ``_parse_llm_response``/``_neutral_signal``/``_SYSTEM_PROMPT``/
    ``_build_user_prompt``);
  * tool schemas + dispatch → ``narrative.tools``;
  * ALL HTTP + ``tool_calls`` JSON extraction → ``openrouter`` (233a).

This module imports NO ``requests`` and never parses a ``tool_calls`` message-dict
beyond the trivial local ``_parse_arguments`` helper.
"""

import json
import logging
import time
from collections.abc import Callable

from config.schema import NarrativeAgentConfig
from contracts.narrative_signal import NarrativeSignal, SOURCE_FALLBACK, SOURCE_LLM
from narrative.sentiment import (
    _SYSTEM_PROMPT,
    _build_user_prompt,
    _neutral_signal,
    _parse_llm_response,
)
from narrative.social_search import SocialSearchInterface
from narrative.tools import build_tool_definitions, execute_tool
from openrouter.wrapper import OpenRouterWrapper
from utils.time import elapsed_ms, now_timestamp

logger = logging.getLogger("polyscalper.narrative.rag")


def _parse_arguments(raw: object) -> dict:
    """Parse a tool_call ``arguments`` JSON string into a dict.

    Trivial + local on purpose (SDK-isolation): the loop never learns the
    ``tool_calls`` wire shape beyond this. Any malformed payload degrades to ``{}``.
    """
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def analyze_with_tools(
    market_id: str,
    *,
    wrapper: OpenRouterWrapper,
    config: NarrativeAgentConfig,
    social_search: SocialSearchInterface,
    context_reader: Callable[[str], dict],
) -> tuple[NarrativeSignal, float]:
    """Bounded (``≤ config.rag_max_turns``) tool-use loop → (signal, total_cost_usd).

    Per turn:
      1. latency-budget check (``config.max_analysis_latency_ms``) → neutral if over;
      2. ``wrapper.complete_with_tools("sentiment", ...)``; accumulate cost;
      3. ``from_fallback`` or ``msg is None`` (cap/timeout/error) → neutral;
      4. ``tool_calls`` → ``execute_tool`` per call, append tool messages, continue;
      5. else parse ``msg["content"]`` via ``_parse_llm_response`` → final signal.
    Turn-limit exhausted with no final answer → neutral.

    FAILURE-SAFE: every non-final exit returns ``_neutral_signal(...)``; the function
    NEVER raises. Mirrors ``analyze_sentiment``: captures ONE ``now = now_timestamp()``,
    mints ``decision_id = f"narrative:{market_id}:{int(now*1000)}"``, and stamps that
    same ``now`` onto EVERY returned ``signal.timestamp`` so the id stays
    byte-reconstructable from ``signal.timestamp`` at settlement.
    """
    start = time.time()
    now = now_timestamp()
    decision_id = f"narrative:{market_id}:{int(now * 1000)}"
    total_cost = 0.0

    messages: list[dict] = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_prompt(market_id, context_reader(market_id))},
    ]
    tools = build_tool_definitions()

    for _turn in range(config.rag_max_turns):
        # (B) timeout — async SLA tripped between turns.
        if elapsed_ms(start) > config.max_analysis_latency_ms:
            return (
                _neutral_signal(
                    market_id, SOURCE_FALLBACK, True,
                    f"latency {elapsed_ms(start):.0f}ms", timestamp=now,
                ),
                total_cost,
            )

        msg, cost, from_fallback = wrapper.complete_with_tools(
            "sentiment",
            messages,
            tools=tools,
            max_tokens=config.sentiment_max_tokens,
            temperature=config.sentiment_temperature,
            decision_id=decision_id,
            feature="narrative",
        )
        total_cost += cost

        # (A) cap / non-retryable error — wrapper short-circuited to (None, 0.0, True).
        if from_fallback or msg is None:
            return (
                _neutral_signal(
                    market_id, SOURCE_FALLBACK, True, "openrouter_fallback", timestamp=now
                ),
                total_cost,
            )

        messages.append(msg)
        tool_calls = msg.get("tool_calls") or []
        if tool_calls:
            for call in tool_calls:
                fn = call["function"]
                result = execute_tool(
                    fn["name"],
                    _parse_arguments(fn["arguments"]),
                    social_search=social_search,
                    context_reader=context_reader,
                    market_id=market_id,
                )
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "name": fn["name"],
                    "content": result,
                })
            continue

        # (D) final answer — parse may yield (NEUTRAL, 0.0) but stays SOURCE_LLM /
        # from_fallback=False, IDENTICAL to analyze_sentiment's malformed path.
        content = msg.get("content")
        bias, confidence = _parse_llm_response(content)
        return (
            NarrativeSignal(
                market_id=market_id,
                bias=bias,
                confidence=confidence,
                timestamp=now,
                source=SOURCE_LLM,
                from_fallback=False,
                summary=content.strip()[:200] if content else "",
            ),
            total_cost,
        )

    # (C) turn-limit exhausted with no final answer.
    return (
        _neutral_signal(market_id, SOURCE_FALLBACK, True, "rag_turn_limit", timestamp=now),
        total_cost,
    )
