"""Route unified orders to venue-specific ExecutionAdapter implementations."""

from __future__ import annotations

from adapters.interfaces import ExecutionAdapter
from adapters.types import OrderResult, UnifiedOrder


def _norm_venue(v: str) -> str:
    return (v or "").strip().lower()


class VenueExecutionRouter:
    """Dispatches ``UnifiedOrder`` by ``order.venue`` against configured enabled venues."""

    def __init__(self, enabled_venues: list[str]) -> None:
        self._enabled = frozenset(_norm_venue(v) for v in enabled_venues if v)
        self._adapters: dict[str, ExecutionAdapter] = {}

    def register(self, venue: str, adapter: ExecutionAdapter) -> None:
        self._adapters[_norm_venue(venue)] = adapter

    def submit(self, order: UnifiedOrder) -> OrderResult:
        v = _norm_venue(order.venue)
        if v not in self._enabled:
            return OrderResult(
                filled=False,
                fill_price=None,
                size=0.0,
                reject_reason="venue_disabled",
            )
        ad = self._adapters.get(v)
        if ad is None:
            return OrderResult(
                filled=False,
                fill_price=None,
                size=0.0,
                reject_reason="no_adapter",
            )
        return ad.submit_order(order)
