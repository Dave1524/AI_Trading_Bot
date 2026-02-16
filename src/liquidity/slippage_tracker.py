"""STRAT-004: Slippage tracking with rolling window and adaptive thresholds.

- FR-03: Track expected vs actual fill price per trade
- FR-04: Rolling 50-trade window; if avg slippage > 1%, increase min_liquidity by 25% and alert
- FR-06: Per-market threshold adjustments
"""

import logging
from collections import deque
from typing import Any

from contracts import SlippageRecord

logger = logging.getLogger(__name__)

# Minimum trades before triggering breach (edge case §6.4)
MIN_SAMPLE_FOR_BREACH = 20


class SlippageTracker:
    """Tracks per-trade slippage and manages adaptive liquidity thresholds.

    Maintains a rolling window of SlippageRecords per market (or global).
    When the average slippage over the window exceeds the alert threshold,
    the effective min_liquidity_usd is increased by the breach multiplier.
    """

    def __init__(
        self,
        window_size: int = 50,
        alert_pct: float = 0.01,
        breach_multiplier: float = 1.25,
        min_sample: int = MIN_SAMPLE_FOR_BREACH,
    ):
        self._window_size = window_size
        self._alert_pct = alert_pct
        self._breach_multiplier = breach_multiplier
        self._min_sample = min_sample

        # Per-market rolling windows: market_id -> deque of SlippageRecord
        self._records: dict[str, deque[SlippageRecord]] = {}

        # Per-market breach count (how many times threshold was raised)
        self._breach_count: dict[str, int] = {}

        # Track whether a breach is currently active (to fire only once per crossing)
        self._breach_active: dict[str, bool] = {}

    def record(self, market_id: str, slippage_record: SlippageRecord) -> bool:
        """Record a slippage observation. Returns True if a NEW breach was triggered.

        Only fires once per threshold crossing. If avg drops below threshold
        and then rises again, it fires again.
        """
        if market_id not in self._records:
            self._records[market_id] = deque(maxlen=self._window_size)
            self._breach_count[market_id] = 0
            self._breach_active[market_id] = False

        self._records[market_id].append(slippage_record)

        currently_breached = self._is_breached(market_id)

        if currently_breached and not self._breach_active.get(market_id, False):
            # New breach crossing
            self._breach_active[market_id] = True
            self._breach_count[market_id] += 1
            logger.warning(
                "STRAT-004 ALERT: Slippage breach for market %s — "
                "avg slippage %.4f > %.4f over %d trades. "
                "Min liquidity increased (breach #%d).",
                market_id,
                self.average_slippage(market_id),
                self._alert_pct,
                len(self._records[market_id]),
                self._breach_count[market_id],
            )
            return True
        elif not currently_breached:
            # Reset breach active flag when avg drops below threshold
            self._breach_active[market_id] = False

        return False

    def average_slippage(self, market_id: str) -> float:
        """Average slippage_pct for a market's rolling window."""
        records = self._records.get(market_id)
        if not records:
            return 0.0
        return sum(r.slippage_pct for r in records) / len(records)

    def trade_count(self, market_id: str) -> int:
        """Number of trades in the rolling window for a market."""
        return len(self._records.get(market_id, []))

    def breach_count(self, market_id: str) -> int:
        """Number of times the slippage threshold was breached for a market."""
        return self._breach_count.get(market_id, 0)

    def effective_min_liquidity(self, market_id: str, base_min_liquidity: float) -> float:
        """Compute effective min_liquidity after breach adjustments.

        Each breach multiplies base by breach_multiplier^n (compounding).
        e.g. $5000 -> $6250 after 1 breach (1.25x), -> $7812.50 after 2 breaches.
        """
        n = self._breach_count.get(market_id, 0)
        return base_min_liquidity * (self._breach_multiplier ** n)

    def _is_breached(self, market_id: str) -> bool:
        """Check if average slippage exceeds threshold (with min sample guard)."""
        records = self._records.get(market_id)
        if not records or len(records) < self._min_sample:
            return False
        avg = sum(r.slippage_pct for r in records) / len(records)
        return avg > self._alert_pct

    def reset(self, market_id: str | None = None) -> None:
        """Reset tracker for a specific market or all markets."""
        if market_id:
            self._records.pop(market_id, None)
            self._breach_count.pop(market_id, None)
            self._breach_active.pop(market_id, None)
        else:
            self._records.clear()
            self._breach_count.clear()
            self._breach_active.clear()
