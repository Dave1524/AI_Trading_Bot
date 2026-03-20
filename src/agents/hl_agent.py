"""HL-PR-16: HLTradingAgent — async live trading loop for Hyperliquid.

Wires together:
  HLWebSocketClient → OnlineFeatureEngine → strategies → OrderManagementSystem
  with MetricsEmitter, HealthChecker, LatencyTracker, and risk components.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from domain import Candle
from domain.clock import SystemClock
from domain.types import Timeframe
from execution.oms import OrderManagementSystem
from execution.paper_sim import PaperSim
from features.online import OnlineFeatureEngine
from monitoring.health import HealthChecker
from monitoring.latency import LatencyTracker
from monitoring.metrics import MetricsEmitter
from redis_layer.operations import RedisOperations
from risk.hl_circuit_breakers import HLCircuitBreaker
from risk.hl_kill_switch import HLKillSwitch
from risk.hl_limits import HLRiskLimits
from pre_trade import PreTradeContextValidator, build_context_from_signal
from risk.hl_sizing import compute_size
from strategy import (
    BreakoutStrategy,
    MeanReversionStrategy,
    Signal,
    TrendContinuationStrategy,
    publish_signal,
)
from storage.database import DatabaseManager
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.meta import HLMeta
from venues.hyperliquid.stream_writer import StreamWriter
from venues.hyperliquid.ws_client import HLWebSocketClient

logger = logging.getLogger("polyscalper.agents.hl")

HEALTH_LOG_INTERVAL_SEC = 60.0


class HLTradingAgent:
    """Async trading agent for Hyperliquid perpetuals.

    Runs in paper_mode=True by default. Live mode is not implemented.
    """

    def __init__(
        self,
        config: HLConfig,
        meta: HLMeta,
        redis_ops: RedisOperations,
        risk_config: dict,
        strategy_config: dict,
        capital_usd: float = 10_000.0,
        paper_mode: bool = True,
        db: DatabaseManager | None = None,
    ) -> None:
        if not paper_mode:
            raise NotImplementedError("Live trading mode not implemented — use paper_mode=True")

        self._config = config
        self._meta = meta
        self._redis_ops = redis_ops
        self._risk_config = risk_config
        self._strategy_config = strategy_config
        self._capital_usd = capital_usd
        self._paper_mode = paper_mode
        self._db = db

        # Risk components (shared instances)
        self._kill_switch = HLKillSwitch(redis_ops)
        self._circuit_breaker = HLCircuitBreaker(redis_ops, risk_config)
        self._risk_limits = HLRiskLimits(risk_config)

        # Paper simulator and OMS
        paper_sim = PaperSim()
        self._oms = OrderManagementSystem(
            paper_sim=paper_sim,
            risk_limits=self._risk_limits,
            kill_switch=self._kill_switch,
            circuit_breaker=self._circuit_breaker,
            redis_ops=redis_ops,
            capital_usd=capital_usd,
            db=db,
        )

        # Stream writer (WS events → Redis Streams)
        self._stream_writer = StreamWriter(redis_ops)

        # Feature engine
        self._feature_engine = OnlineFeatureEngine(redis_ops)

        # Per-symbol strategy instances (one set per symbol — strategies are stateful)
        self._strategies: dict[str, list] = {}
        for symbol in config.symbols:
            self._strategies[symbol] = [
                TrendContinuationStrategy(strategy_config),
                MeanReversionStrategy(strategy_config),
                BreakoutStrategy(strategy_config),
            ]

        # WebSocket client (callback = self._on_message)
        self._ws = HLWebSocketClient(config, self._on_message)

        # Pre-trade framework gate (Phase 2)
        self._pre_trade_validator = PreTradeContextValidator(
            min_completeness_fields=int(
                strategy_config.get("pre_trade_min_fields", 5)
            ),
            blocking=bool(strategy_config.get("pre_trade_blocking", False)),
        )

        # Exchange clock (EMA offset tracking + staleness gate)
        self._clock = SystemClock(redis_ops)

        # Monitoring
        self._metrics = MetricsEmitter(redis_ops)
        self._latency = LatencyTracker(redis_ops)
        self._health = HealthChecker(self._ws, redis_ops, self._kill_switch)

    async def run(self) -> None:
        """Main loop. Runs until cancelled or kill switch activates."""
        logger.info("HLTradingAgent starting (paper_mode=%s, symbols=%s)", self._paper_mode, self._config.symbols)

        # Subscribe to feeds for each symbol
        for symbol in self._config.symbols:
            self._ws.subscribe("l2Book", symbol)
            self._ws.subscribe("trades", symbol)
            self._ws.subscribe("candle", symbol, interval="1m")
            self._ws.subscribe("activeAssetCtx", symbol)

        # Start WS reconnect loop in background
        await self._ws.connect()

        # Start health reporting loop
        health_task = asyncio.create_task(self._health_loop())

        try:
            while not self._kill_switch.is_active():
                await asyncio.sleep(1.0)
            logger.warning("HLTradingAgent: kill switch activated — halting")
        except asyncio.CancelledError:
            logger.info("HLTradingAgent: CancelledError — shutting down")
        except KeyboardInterrupt:
            logger.info("HLTradingAgent: KeyboardInterrupt — shutting down")
        finally:
            health_task.cancel()
            try:
                await health_task
            except asyncio.CancelledError:
                pass
            await self._ws.disconnect()
            logger.info("HLTradingAgent shutdown complete")

    def _on_message(self, raw_event: Any, snapshot: bool = False) -> None:
        """WS callback: normalize → feature engine → bar-close dispatch.

        E2E latency is recorded from entry to completion of _on_bar_close.
        """
        start_ms = time.monotonic() * 1000
        try:
            self._health.record_event()
            if not snapshot:
                self._stream_writer.write(raw_event)
            self._feature_engine.on_event(raw_event)

            # Update exchange clock and check for skew (writes system:data_stale if skewed)
            _ts = getattr(raw_event, "exchange_ts", None)
            if _ts is None and isinstance(raw_event, list) and raw_event:
                _ts = getattr(raw_event[0], "exchange_ts", None)
            if _ts is not None:
                self._clock.update_from_exchange(_ts)
                self._clock.skew_ok()

            # Dispatch bar-close processing only for M1 candles
            if isinstance(raw_event, Candle) and raw_event.timeframe == Timeframe.M1:
                self._on_bar_close(raw_event.market)
        except Exception:
            logger.error("_on_message: unexpected error", exc_info=True)
        finally:
            elapsed_ms = time.monotonic() * 1000 - start_ms
            self._latency.record("e2e", elapsed_ms)

    def _on_bar_close(self, symbol: str) -> None:
        """Run strategies and submit signals to OMS on each M1 bar close.

        For each strategy that fires:
          1. Compute position size (overrides Signal.size placeholder).
          2. Publish signal to Redis stream.
          3. Submit to OMS; emit metrics.
          4. If circuit breaker tripped, activate kill switch.
        """
        strategies = self._strategies.get(symbol, [])
        if not strategies:
            return

        features = self._feature_engine.get_snapshot(symbol)
        atr = features.get("atr_1m")
        ref_px: float = features.get("mark_px") or features.get("oracle_px") or 1.0

        for strategy in strategies:
            try:
                signal: Signal | None = strategy.on_bar(features)
                if signal is None:
                    continue

                self._metrics.increment("signals_total")

                # AC-4: override placeholder size with stop-distance sizing
                # Signal dataclass has no .price attribute by default; inject it here
                signal.price = ref_px  # type: ignore[attr-defined]
                signal.size = compute_size(signal, self._capital_usd, atr, self._risk_config)

                # Publish to Redis stream
                publish_signal(self._redis_ops, signal)

                # Pre-trade framework: build context and validate (Phase 1 + 2)
                pre_trade_ctx = build_context_from_signal(
                    symbol=symbol,
                    setup_id=signal.setup_id,
                    side=signal.side.value,
                    confidence=signal.confidence,
                    exchange_ts=signal.exchange_ts,
                    features=features,
                )
                passed, pre_trade_score, block_reason = self._pre_trade_validator.validate(
                    pre_trade_ctx
                )
                if not passed:
                    logger.info(
                        "Pre-trade gate blocked (symbol=%s setup=%s): %s",
                        symbol,
                        signal.setup_id,
                        block_reason,
                    )
                    self._metrics.increment("rejects_total")
                    continue

                if block_reason:
                    logger.debug(
                        "Pre-trade LOG-ONLY: %s (symbol=%s)", block_reason, symbol
                    )

                # Submit to OMS; use feature engine's current L2 so paper sim can fill
                oracle_px = features.get("oracle_px")
                mid_px = features.get("mark_px") or oracle_px
                l2_snapshot = self._feature_engine.get_l2_snapshot(symbol)

                result = self._oms.submit(
                    signal,
                    l2_snapshot=l2_snapshot,
                    oracle_px=oracle_px,
                    mid_px=mid_px,
                    pre_trade_context=pre_trade_ctx,
                    pre_trade_score=pre_trade_score,
                )

                if result.filled:
                    self._metrics.increment("fills_total")
                else:
                    self._metrics.increment("rejects_total")
                    # AC-6: circuit breaker trip → activate kill switch
                    if result.reject_reason == "circuit_breaker":
                        self._kill_switch.activate("circuit_breaker_tripped")
                        logger.warning(
                            "Kill switch activated by circuit breaker (symbol=%s)", symbol
                        )

            except Exception:
                logger.error(
                    "_on_bar_close: error processing strategy %s for symbol %s",
                    type(strategy).__name__,
                    symbol,
                    exc_info=True,
                )

    async def _health_loop(self) -> None:
        """Log health status every 60 seconds."""
        while True:
            try:
                await asyncio.sleep(HEALTH_LOG_INTERVAL_SEC)
                health = self._health.check()
                level = (
                    logging.WARNING
                    if not health["ws_connected"] or not health["data_fresh"]
                    else logging.INFO
                )
                logger.log(
                    level,
                    "Health: ws_connected=%s data_fresh=%s kill_switch_active=%s last_event_age=%.1fs",
                    health["ws_connected"],
                    health["data_fresh"],
                    health["kill_switch_active"],
                    health["last_event_age_sec"],
                )
            except asyncio.CancelledError:
                break
            except Exception:
                logger.error("_health_loop: unexpected error", exc_info=True)
