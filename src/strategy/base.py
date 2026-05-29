"""Base strategy interface and Signal dataclass for Hyperliquid strategies.

All strategies implement BaseStrategy.on_bar(features) -> Signal | None.
publish_signal() writes an emitted Signal to the Redis Stream hl:signals:{symbol}.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from domain.types import Side
from redis_layer.keys import hl_signals
from redis_layer.operations import RedisOperations


@dataclass
class Signal:
    """Trading signal emitted by a strategy.

    Fields:
        symbol:      Exchange asset symbol (e.g. "BTC")
        side:        LONG or SHORT
        size:        Placeholder order size in contracts (position sizing in HL-PR-09)
        confidence:  Strategy confidence in [0, 1]
        setup_id:    Strategy identifier (e.g. "hl_trend_continuation")
        metadata:    Diagnostic key/value pairs for logging
        exchange_ts: Snapshot timestamp in ms (from features["updated_ts_ms"])
        price:       Reference price (mark/oracle) at signal emission; None until enriched by the pipeline.
    """

    symbol: str
    side: Side
    size: float
    confidence: float
    setup_id: str
    metadata: dict = field(default_factory=dict)
    exchange_ts: int = 0
    price: float | None = None


class BaseStrategy(ABC):
    """Abstract base for all HL trading strategies.

    Subclasses implement on_bar(features) -> Signal | None.
    All strategy logic must:
      1. Check RegimeFilter.volatility_lockout() FIRST — mandatory, never skip.
      2. Check appropriate regime gate (is_trend / is_range).
      3. Evaluate entry conditions.
      4. Return Signal on match, None otherwise (never raise).
    """

    def __init__(self, config: dict) -> None:
        self.config = config

    @abstractmethod
    def on_bar(self, features: dict) -> Signal | None:
        """Evaluate a feature snapshot and return a Signal or None.

        Args:
            features: Snapshot dict from OnlineFeatureEngine.get_snapshot().
                      All FEATURE_NAMES keys are present; values may be None during warmup.

        Returns:
            Signal if entry conditions and regime gate are met, else None.
        """


def publish_signal(redis_ops: RedisOperations, signal: Signal) -> None:
    """Publish a Signal to the Redis Stream hl:signals:{symbol}.

    Fields written (all as str for Redis Stream compatibility):
      exchange_ts, setup_id, side, confidence, symbol, price
    """
    fields = {
        "exchange_ts": str(signal.exchange_ts),
        "setup_id": signal.setup_id,
        "side": signal.side.value,
        "confidence": str(signal.confidence),
        "symbol": signal.symbol,
        "price": str(signal.price or 0.0),
    }
    redis_ops.stream_add(hl_signals(signal.symbol), fields, maxlen=1000)
