"""OrderBook: stateful L2 order book tracker.

Named `OrderBook` (not `L2Book`) to avoid collision with the `domain.events.L2Book`
dataclass which represents a point-in-time snapshot.
"""

from __future__ import annotations

from domain.events import L2Book


class OrderBook:
    """Maintains the current best bid/ask and previous snapshot for OFI calculation."""

    def __init__(self) -> None:
        self._bids: list[list[float]] = []
        self._asks: list[list[float]] = []
        self._prev_bids: list[list[float]] = []
        self._prev_asks: list[list[float]] = []

    def update(self, l2_event: L2Book) -> None:
        """Apply a new L2Book snapshot, preserving the previous state."""
        self._prev_bids = list(self._bids)
        self._prev_asks = list(self._asks)
        self._bids = l2_event.bids
        self._asks = l2_event.asks

    def best_bid(self) -> float | None:
        """Best bid price, or None if the book is empty."""
        return self._bids[0][0] if self._bids else None

    def best_ask(self) -> float | None:
        """Best ask price, or None if the book is empty."""
        return self._asks[0][0] if self._asks else None

    def depth_at_pct(self, pct: float, side: str) -> float:
        """Total quantity within `pct`% of mid on the given side.

        Args:
            pct: percentage distance from mid (e.g. 0.5 for 0.5%).
            side: "bid" or "ask".

        Returns 0.0 if mid cannot be computed.
        """
        bid = self.best_bid()
        ask = self.best_ask()
        if bid is None or ask is None:
            return 0.0
        mid = (bid + ask) / 2.0
        if mid == 0.0:
            return 0.0

        levels = self._bids if side == "bid" else self._asks
        threshold = pct / 100.0
        return sum(level[1] for level in levels if abs(level[0] - mid) / mid <= threshold)

    @property
    def bids(self) -> list[list[float]]:
        return self._bids

    @property
    def asks(self) -> list[list[float]]:
        return self._asks

    @property
    def prev_bids(self) -> list[list[float]]:
        return self._prev_bids

    @property
    def prev_asks(self) -> list[list[float]]:
        return self._prev_asks
