"""Narrative detection modules (SPEC-005).

Submodules:
- sentiment: LLM-based directional bias via OpenRouter
- social_search: Semantic search interface (stub for MVP)
- signal_writer: Redis read/write for signal:narrative:{market_id}
"""

from .sentiment import analyze_sentiment
from .rag import analyze_with_tools
from .social_search import SocialSearchInterface, StubSocialSearch, SocialPost
from .signal_writer import write_narrative_signal, read_narrative_signal

__all__ = [
    "analyze_sentiment",
    "analyze_with_tools",
    "SocialSearchInterface",
    "StubSocialSearch",
    "SocialPost",
    "write_narrative_signal",
    "read_narrative_signal",
]
