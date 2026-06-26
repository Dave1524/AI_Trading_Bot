"""RegimeClassifierAgent — reads HL features, classifies regime, publishes regime:current.

Thin publish-only agent (Story 231). Mirrors HLTAAgent's lifecycle scaffolding
(HeartbeatPublisher / SafeStateManager / RedisHealthGuard / SyncCycleLoop) but does
one job: gate on data freshness, read hl:features:{symbol}:latest, change-detect on
updated_ts_ms, classify, and write hl:regime:current:{symbol} as JSON. Zero readers on
first ship — no coupling to TA / Risk / Executor.
"""

from __future__ import annotations

import json
import logging
import time

from agents.base import BaseAgent
from agents.concerns import (
    HeartbeatPublisher,
    RedisHealthGuard,
    SafeStateManager,
    SyncCycleLoop,
)
from agents.staleness_gate import is_data_fresh
from config.schema import GlobalConfig
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, regime_current
from strategy.regime_classifier import RegimeClassifier, RegimeDecision
from venues.hyperliquid.config import HLConfig

logger = logging.getLogger("polyscalper.agents.hl_regime")

_CYCLE_INTERVAL_SEC = 60.0


class RegimeClassifierAgent(BaseAgent):
    """HL regime classifier — publish-only, zero readers on first ship.

    Reads feature snapshots from hl:features:{symbol}:latest (written by
    HLDataPipelineAgent), classifies on each new bar (detected by updated_ts_ms
    change), and writes hl:regime:current:{symbol}. A stale cycle
    (system:data_stale=1) writes nothing; warmup classifications write nothing.
    """

    def __init__(
        self,
        config: GlobalConfig,
        hl_config: HLConfig,
        redis_client: RedisClient,
        regime_config: dict,
    ) -> None:
        super().__init__("hl_regime", config, redis_client)
        self._hl_config = hl_config
        self._regime_config = regime_config

        # Per-symbol classifier instances (stateful — persist across cycles).
        self._classifiers: dict[str, RegimeClassifier] = {}

        # Change detection: last-processed updated_ts_ms per symbol.
        self._last_processed_ts: dict[str, int] = {}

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
        """60-second cadence — regime shifts on a far slower clock than signals."""
        return _CYCLE_INTERVAL_SEC

    def _run_loop(self) -> None:
        self._sync_loop.run()

    def _initialize(self) -> None:
        """Create one classifier per symbol; start the heartbeat."""
        try:
            for symbol in self._hl_config.symbols:
                self._classifiers[symbol] = RegimeClassifier(self._regime_config)
                self._last_processed_ts[symbol] = 0
            logger.info(
                "[hl_regime] Initialized with symbols=%s", self._hl_config.symbols
            )
        except Exception as e:
            self._safe_state.enter(f"init_failure: {e}")
            raise
        self._heartbeat.start()

    def run_cycle(self) -> None:
        """Classify each symbol on new feature data; publish-only, never trades."""
        if not is_data_fresh(self.redis_ops):
            logger.warning("[hl_regime] Data stale — skipping cycle")
            return
        for symbol in self._hl_config.symbols:
            self._classify_symbol(symbol)

    def _classify_symbol(self, symbol: str) -> None:
        raw = self.redis_ops.string_get(hl_features(symbol))
        if not raw:
            return
        features = json.loads(raw)
        updated_ts = features.get("updated_ts_ms", 0) or 0
        if updated_ts <= self._last_processed_ts.get(symbol, 0):
            return
        self._last_processed_ts[symbol] = updated_ts
        decision = self._classifiers[symbol].classify(features)
        if decision is None:
            return  # warmup — no write
        self._publish(symbol, decision)

    def _publish(self, symbol: str, decision: RegimeDecision) -> None:
        payload = {
            "regime": decision.regime,
            "adx": decision.adx,
            "atr_pct": decision.atr_pct,
            "atr_percentile": decision.atr_percentile,
            "confidence": decision.confidence,
            "symbol": symbol,
            "ts_ms": int(time.time() * 1000),
        }
        self.redis_ops.string_set(regime_current(symbol), json.dumps(payload))
        logger.debug(
            "Regime: symbol=%s regime=%s adx=%.1f atr_pct=%.1f confidence=%.2f",
            symbol,
            decision.regime,
            decision.adx,
            decision.atr_pct,
            decision.confidence,
        )

    def _cleanup(self) -> None:
        """Stop heartbeat; no other resources to release."""
        self._heartbeat.stop()
