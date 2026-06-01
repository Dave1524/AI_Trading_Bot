"""HLTAAgent — reads features from Redis, evaluates strategies, publishes signals."""

from __future__ import annotations

import json
import logging

from agents.base import BaseAgent
from agents.concerns import (
    HeartbeatPublisher,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from agents.staleness_gate import is_data_fresh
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

        sys_cfg = config.system
        self._heartbeat = HeartbeatPublisher(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            status_callback=lambda: self._status,
            interval_sec=sys_cfg.heartbeat_interval_sec,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._safe_state = SafeStateManager(
            agent_name=self.name,
            redis_ops=self.redis_ops,
            ttl_sec=sys_cfg.heartbeat_ttl_sec,
        )
        self._redis_health = RedisHealthGuard(
            agent_name=self.name,
            redis_client=self.redis_client,
            base_delay_sec=sys_cfg.redis_reconnect_base_delay_sec,
            max_delay_sec=sys_cfg.redis_reconnect_max_delay_sec,
        )
        self._sync_loop = SyncCycleLoop(
            agent_name=self.name,
            shutdown_event=self._shutdown_event,
            run_cycle=self.run_cycle,
            interval_sec_callable=self._get_cycle_interval_sec,
            safe_state=self._safe_state,
            redis_health=self._redis_health,
            running_callback=lambda: self._running,
            pause_resume_callbacks=(self._pause, self._resume),
        )

    def _get_cycle_interval_sec(self) -> float:
        """1-second cadence for responsive bar-close detection."""
        return 1.0

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize(self) -> None:
        """Create per-symbol strategy instances and init metrics."""
        try:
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
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def run_cycle(self) -> None:
        """Read feature snapshots; evaluate strategies on new data."""
        if not is_data_fresh(self.redis_ops):
            logger.warning("[hl_ta] Data stale — skipping cycle")
            return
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
                signal.price = ref_px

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
        """Stop heartbeat; no other resources to release."""
        self._heartbeat.stop()
