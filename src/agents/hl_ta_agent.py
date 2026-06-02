"""HLTAAgent — reads features from Redis, evaluates strategies, publishes signals."""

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
from monitoring.metrics import MetricsEmitter
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_risk_feedback
from strategy import (
    BreakoutStrategy,
    MeanReversionStrategy,
    Signal,
    TrendContinuationStrategy,
    publish_signal,
)
from strategy.feedback import FEEDBACK_WINDOW_SEC, compute_feedback_threshold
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

            # Story 213 (AGT-03): read Risk → TA feedback at cycle start and derive
            # the effective confidence threshold for this symbol this cycle.
            threshold = self._read_feedback_threshold(symbol)
            self._evaluate_strategies(symbol, features, threshold)

    def _read_feedback_threshold(self, symbol: str) -> float:
        """Derive the effective confidence threshold from Risk → TA feedback.

        Story 213 (AGT-03). Reads the hl:risk:feedback:{symbol} hash. The base is
        ``self.config.risk.min_confidence_threshold``. If a rejection landed within
        the last FEEDBACK_WINDOW_SEC (60s), the base is raised by one config delta
        (bounded by the config cap) via ``compute_feedback_threshold``; otherwise the
        base is returned unchanged.

        Fail-safe: an empty hash or a malformed ``ts_ms`` returns the base.
        """
        base = self.config.risk.min_confidence_threshold
        feedback = self.redis_ops.hash_get(hl_risk_feedback(symbol))
        if not feedback:
            return base
        try:
            ts_ms = int(feedback["ts_ms"])
        except (KeyError, ValueError, TypeError):
            return base
        if (int(time.time() * 1000) - ts_ms) <= FEEDBACK_WINDOW_SEC * 1000:
            return compute_feedback_threshold(
                base,
                delta=self.config.risk.risk_feedback_threshold_delta,
                cap=self.config.risk.risk_feedback_threshold_cap,
            )
        return base

    def _evaluate_strategies(
        self, symbol: str, features: dict, threshold: float
    ) -> None:
        """Run all strategies for a symbol; publish only the top-confidence signal.

        When more than one strategy fires in a cycle, the signals are ranked and
        only the winner is published to hl:signals:{symbol}; each suppressed
        signal is logged at INFO with its setup_id, the winner's setup_id, and
        the confidence delta. This gives downstream Risk a single, unambiguous
        setup per symbol per cycle (Story 212 / AGT-02).
        """
        strategies = self._strategies.get(symbol, [])
        if not strategies:
            return

        ref_px: float = features.get("mark_px") or features.get("oracle_px") or 1.0

        # Collect all firing signals first; publication is gated to the winner.
        fired: list[Signal] = []
        for strategy in strategies:
            try:
                signal: Signal | None = strategy.on_bar(features)
                if signal is None:
                    continue

                # --- Story 213 (AGT-03) confidence gate ---------------------
                # Risk → TA back-pressure: drop signals below the (possibly
                # feedback-raised) threshold before publication. A dropped signal
                # is NOT counted in signals_total and never reaches the Story 212
                # prioritization path below.
                if signal.confidence < threshold:
                    continue
                # -----------------------------------------------------------

                assert self._metrics is not None
                self._metrics.increment("signals_total")

                # Enrich signal with reference price (no sizing — that's Phase 4 Risk agent)
                signal.price = ref_px
                fired.append(signal)

            except Exception:
                logger.error(
                    "_evaluate_strategies: error in %s for %s",
                    type(strategy).__name__,
                    symbol,
                    exc_info=True,
                )

        if not fired:
            return

        if len(fired) == 1:
            self._publish(fired[0], ref_px)
            return

        winner, suppressed = self._select_top_signal(fired)
        self._publish(winner, ref_px)
        for sig in suppressed:
            logger.info(
                "Signal suppressed: symbol=%s setup=%s confidence=%.2f "
                "lost to setup=%s confidence=%.2f delta=%.2f",
                sig.symbol,
                sig.setup_id,
                sig.confidence,
                winner.setup_id,
                winner.confidence,
                winner.confidence - sig.confidence,
            )

    def _select_top_signal(
        self, signals: list[Signal]
    ) -> tuple[Signal, list[Signal]]:
        """Return (winner, suppressed). Rank by confidence desc, then setup_id asc.

        Deterministic and reproducible across runs (tie-break by setup_id
        alphabetical). Precondition: len(signals) >= 1. Does not mutate the
        input list.
        """
        ranked = sorted(signals, key=lambda s: (-s.confidence, s.setup_id))
        return ranked[0], ranked[1:]

    def _publish(self, signal: Signal, ref_px: float) -> None:
        """Publish the winning signal to the stream and emit the debug trace."""
        publish_signal(self.redis_ops, signal)
        logger.debug(
            "Signal: symbol=%s setup=%s side=%s confidence=%.2f price=%.2f",
            signal.symbol,
            signal.setup_id,
            signal.side.value,
            signal.confidence,
            ref_px,
        )

    def _cleanup(self) -> None:
        """Stop heartbeat; no other resources to release."""
        self._heartbeat.stop()
