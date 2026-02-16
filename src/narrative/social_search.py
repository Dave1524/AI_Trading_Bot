"""Semantic search interface for social data (SPEC-005 FR-01).

MVP: StubSocialSearch returns empty — active scraping deferred (AC-04).
Post-MVP: implement XSocialSearch, RedditSocialSearch adapters.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class SocialPost:
    """A single social media post relevant to a market."""

    text: str
    source: str             # "x" | "reddit" | "stub"
    timestamp: float        # epoch seconds
    velocity_score: float   # [0.0, 1.0] how fast this topic is trending


class SocialSearchInterface(ABC):
    """Abstract interface for social/semantic search providers."""

    @abstractmethod
    def search(self, keywords: list[str], market_id: str) -> list[SocialPost]:
        """Search for social posts matching keywords for a given market.

        Returns list of SocialPost, ordered by relevance/recency.
        May return empty list if no data available.
        """

    @abstractmethod
    def is_available(self) -> bool:
        """Check if the search provider is available and configured."""


class StubSocialSearch(SocialSearchInterface):
    """MVP stub — returns empty results. System runs without narrative enrichment (AC-04)."""

    def search(self, keywords: list[str], market_id: str) -> list[SocialPost]:
        return []

    def is_available(self) -> bool:
        return False
