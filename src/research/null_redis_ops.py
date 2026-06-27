"""No-op RedisOperations stub for offline feature replay (RESEARCH-001 §9).

Research-only: never imported by the live bot/engine. ``OnlineFeatureEngine`` persists
each snapshot / closed candle to Redis as a side effect; the label harness drives it
purely for its in-memory feature state, so every write is a no-op. Defining this here
(rather than importing ``backtest.simulator._NullRedisOps``) keeps the harness library
free of that module's heavy ``pandas`` dependency.

Implements exactly the four methods ``OnlineFeatureEngine`` calls — a new engine write
path would surface as an ``AttributeError`` rather than silently passing.
"""

from __future__ import annotations


class NullRedisOps:
    """Swallow every Redis write the feature engine performs during replay."""

    def string_set(self, key: str, value: str, ttl: int | None = None) -> None:
        return None

    def sorted_set_add(self, key: str, mapping: dict[str, float]) -> None:
        return None

    def sorted_set_remove_range_by_score(self, key: str, min_score: float, max_score: float) -> None:
        return None

    def sorted_set_trim(self, key: str, max_count: int) -> None:
        return None
