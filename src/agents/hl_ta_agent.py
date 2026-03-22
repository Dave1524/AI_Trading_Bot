"""HLTAAgent — reads features from Redis, evaluates strategies, publishes signals."""

from __future__ import annotations

import json
import logging

from agents.base import BaseAgent
from config.schema import GlobalConfig
from monitoring.metrics import MetricsEmitter
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features
from strategy import (
    BreakoutStrategy,
    MeanReversionStrategy,
    Signal,
    TrendContinuationStrategy,
    publish_signal,
)
from venues.hyperliquid.config import HLConfig

logger = logging.getLogger("polyscalper.agents.hl_ta")


class HLTAAgent(BaseAgent):
    """HL Technical Analysis agent — strategies + signal publishing.

    Reads feature snapshots from hl:features:{symbol}:latest (written by HLDataPipelineAgent).
    Evaluates strategies on each new bar (detected by updated_ts_ms change).
    Publishes signals to hl:signals:{symbol} stream.

    Position sizing is NOT done here — placeholder size from strategy.
    Sizing is done by the consumer (monolith Mode C, or Risk agent in Phase 4).
    """

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        strategy_config: dict,
    ) -> None:
        super().__init__("hl_ta", config, redis_client)
        self._hl_config = hl_config
        self._strategy_config = strategy_config

        # Per-symbol strategy instances (stateful — persist across cycles)
        self._strategies: dict[str, list] = {}

        # Change detection: last-processed updated_ts_ms per symbol
        self._last_processed_ts: dict[str, int] = {}

        # Metrics
        self._metrics: MetricsEmitter | None = None

    def _get_cycle_interval_sec(self) -> float:
        """1-second cadence for responsive bar-close detection."""
        return 1.0

    def _initialize(self) -> None:
        """Create per-symbol strategy instances and init metrics."""
        for symbol in self._hl_config.symbols:
            self._strategies[symbol] = [
                TrendContinuationStrategy(self._strategy_config),
                MeanReversionStrategy(self._strategy_config),
                BreakoutStrategy(self._strategy_config),
            ]
            self._last_processed_ts[symbol] = 0
        self._metrics = MetricsEmitter(self.redis_ops)
        logger.info(
            "[hl_ta] Initialized with symbols=%s, strategies=%d per symbol",
            self._hl_config.symbols,
            3,
        )

    def run_cycle(self) -> None:
        """Read feature snapshots; evaluate strategies on new data."""
        for symbol in self._hl_config.symbols:
            raw = self.redis_ops.string_get(hl_features(symbol))
            if not raw:
                continue

            features = json.loads(raw)
            updated_ts = features.get("updated_ts_ms", 0) or 0

            # Change detection: skip if already processed this snapshot
            if updated_ts <= self._last_processed_ts.get(symbol, 0):
                continue

            self._last_processed_ts[symbol] = updated_ts
            self._evaluate_strategies(symbol, features)

    def _evaluate_strategies(self, symbol: str, features: dict) -> None:
        """Run all strategies for a symbol; publish signals for those that fire."""
        strategies = self._strategies.get(symbol, [])
        if not strategies:
            return

        ref_px: float = features.get("mark_px") or features.get("oracle_px") or 1.0

        for strategy in strategies:
            try:
                signal: Signal | None = strategy.on_bar(features)
                if signal is None:
                    continue

                assert self._metrics is not None
                self._metrics.increment("signals_total")

                # Enrich signal with reference price (no sizing — that's Phase 4 Risk agent)
                signal.price = ref_px  # type: ignore[attr-defined]

                # Publish to Redis stream
                publish_signal(self.redis_ops, signal)

                logger.debug(
                    "Signal: symbol=%s setup=%s side=%s confidence=%.2f price=%.2f",
                    signal.symbol,
                    signal.setup_id,
                    signal.side.value,
                    signal.confidence,
                    ref_px,
                )

            except Exception:
                logger.error(
                    "_evaluate_strategies: error in %s for %s",
                    type(strategy).__name__,
                    symbol,
                    exc_info=True,
                )

    def _cleanup(self) -> None:
        """No-op — no threads, WS, or connections to close."""
        pass
