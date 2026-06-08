"""Pure tool registry + dispatcher for the NarrativeAgent RAG loop (Story 233a).

Two concerns, no transport:
  * ``build_tool_definitions()`` — static OpenRouter/OpenAI function-tool JSON.
  * ``execute_tool(name, args, *, social_search, context_reader, market_id)`` —
    dispatch a tool call to an injected ``SocialSearchInterface`` / context reader
    and return a compact JSON string.

This module is deliberately pure: it imports only ``json`` and the focused
abstractions it dispatches to (``SocialSearchInterface`` for the type hint, an
injected ``context_reader`` callable). It never imports ``requests`` or Redis,
never touches the wrapper/agent, and never parses a ``tool_calls`` message-dict.
The bounded loop that drives it lands in Story 233b.
"""

import json
from collections.abc import Callable

from narrative.social_search import SocialPost, SocialSearchInterface

_COMPACT = (",", ":")


def build_tool_definitions() -> list[dict]:
    """Return the static function-tool definitions exposed to the LLM.

    ``market_id`` is bound by the caller (not the model), so ``get_market_context``
    takes no arguments. A new tool = one entry here + one branch in ``execute_tool``.
    """
    return [
        {
            "type": "function",
            "function": {
                "name": "fetch_news",
                "description": (
                    "Fetch recent social/news posts relevant to the market for "
                    "the given keywords."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "keywords": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["keywords"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_market_context",
                "description": (
                    "Return current market context (odds, liquidity) for the "
                    "active market."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                },
            },
        },
    ]


def _serialize_post(post: SocialPost) -> dict:
    return {
        "text": post.text,
        "source": post.source,
        "timestamp": post.timestamp,
        "velocity_score": post.velocity_score,
    }


def execute_tool(
    name: str,
    args: dict,
    *,
    social_search: SocialSearchInterface,
    context_reader: Callable[[str], dict],
    market_id: str,
) -> str:
    """Dispatch a single tool call and return a compact JSON string.

    Never raises on an unknown tool — returns an ``{"error": ...}`` JSON payload
    so the 233b loop can always feed something back as a tool message.
    """
    if name == "fetch_news":
        posts = social_search.search(args.get("keywords", []), market_id)
        return json.dumps(
            {"posts": [_serialize_post(p) for p in posts]}, separators=_COMPACT
        )
    if name == "get_market_context":
        return json.dumps(context_reader(market_id), separators=_COMPACT)
    return json.dumps({"error": f"unknown tool: {name}"}, separators=_COMPACT)
