"""Market lifecycle state machine for BTC 5-minute markets.

States:
  - trading:       Active market, placing orders allowed
  - transitioning: T-30s before resolution, stop new orders
  - waiting:       Between markets, no trading
"""

import json
import logging
import time
from dataclasses import dataclass, asdict
from enum import Enum

logger = logging.getLogger(__name__)


class LifecycleState(str, Enum):
    TRADING = "trading"
    TRANSITIONING = "transitioning"
    WAITING = "waiting"


@dataclass
class MarketLifecycleData:
    state: LifecycleState
    current_market_id: str | None = None
    next_market_id: str | None = None
    resolution_time: float | None = None
    market_start_time: float | None = None
    last_transition: float = 0.0

    def to_json(self) -> str:
        d = asdict(self)
        d["state"] = self.state.value
        return json.dumps(d)

    @classmethod
    def from_json(cls, raw: str) -> "MarketLifecycleData":
        d = json.loads(raw)
        d["state"] = LifecycleState(d["state"])
        return cls(**d)


# Timing constants
PRE_FETCH_SEC = 90        # T-90s: fetch next market candidates
STOP_ORDERS_SEC = 30      # T-30s: stop placing new orders
POST_RESOLUTION_SEC = 5   # T+5s: confirm new market active


class MarketLifecycle:
    """State machine managing transitions between BTC 5-minute markets."""

    def __init__(self) -> None:
        self._data = MarketLifecycleData(state=LifecycleState.WAITING)

    @property
    def state(self) -> LifecycleState:
        return self._data.state

    @property
    def data(self) -> MarketLifecycleData:
        return self._data

    @property
    def current_market_id(self) -> str | None:
        return self._data.current_market_id

    def is_trading_allowed(self) -> bool:
        return self._data.state == LifecycleState.TRADING

    def activate_market(self, market_id: str, resolution_time: float) -> None:
        """Start trading a new market."""
        now = time.time()
        self._data = MarketLifecycleData(
            state=LifecycleState.TRADING,
            current_market_id=market_id,
            resolution_time=resolution_time,
            market_start_time=now,
            last_transition=now,
        )
        logger.info(
            "[Lifecycle] Activated market %s (resolves at %.0f, in %.0fs)",
            market_id, resolution_time, resolution_time - now,
        )

    def set_next_market(self, market_id: str) -> None:
        """Pre-fetch: set next market candidate for seamless transition."""
        self._data.next_market_id = market_id

    def tick(self) -> LifecycleState:
        """Evaluate state transitions based on current time.

        Call this on every pipeline tick (10-15s).
        Returns the new state.
        """
        now = time.time()
        old_state = self._data.state

        if self._data.state == LifecycleState.TRADING:
            if self._data.resolution_time is not None:
                time_to_resolution = self._data.resolution_time - now

                # T-30s: transition to stop orders
                if time_to_resolution <= STOP_ORDERS_SEC:
                    self._data.state = LifecycleState.TRANSITIONING
                    self._data.last_transition = now
                    logger.info(
                        "[Lifecycle] Transitioning (T-%.0fs) — stopping new orders for %s",
                        time_to_resolution, self._data.current_market_id,
                    )

        elif self._data.state == LifecycleState.TRANSITIONING:
            if self._data.resolution_time is not None:
                time_to_resolution = self._data.resolution_time - now

                # Past resolution time → waiting
                if time_to_resolution <= 0:
                    self._data.state = LifecycleState.WAITING
                    self._data.last_transition = now
                    logger.info(
                        "[Lifecycle] Market %s resolved — waiting for next",
                        self._data.current_market_id,
                    )

        elif self._data.state == LifecycleState.WAITING:
            # If we have a next market, activate after POST_RESOLUTION_SEC
            if self._data.next_market_id is not None:
                time_since_transition = now - self._data.last_transition
                if time_since_transition >= POST_RESOLUTION_SEC:
                    # Auto-activate next market — caller should provide resolution time
                    pass  # Caller handles activation via activate_market()

        if old_state != self._data.state:
            logger.info("[Lifecycle] State: %s -> %s", old_state.value, self._data.state.value)

        return self._data.state

    def restore(self, data: MarketLifecycleData) -> None:
        """Restore state from persisted data (for graceful restart)."""
        self._data = data

    def time_to_resolution(self) -> float | None:
        """Seconds until current market resolves, or None."""
        if self._data.resolution_time is None:
            return None
        return max(0, self._data.resolution_time - time.time())

    def should_prefetch(self) -> bool:
        """True if within PRE_FETCH_SEC of resolution and no next market set."""
        if self._data.resolution_time is None:
            return False
        ttr = self._data.resolution_time - time.time()
        return ttr <= PRE_FETCH_SEC and self._data.next_market_id is None
