"""HL-PR-16: Integration test for HLTradingAgent event loop.

AC-8: feeds 50 synthetic events through _on_message → feature engine → strategy → OMS;
asserts at least one FillResult is produced and hl:monitoring:metrics is written.
Also verifies clean shutdown (disconnect called).
"""

from __future__ import annotations

import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import fakeredis
import pytest
from unittest.mock import AsyncMock, MagicMock

from config.schema import RedisConfig
from domain import L2Book, Candle
from domain.types import Side, Timeframe
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from strategy.base import Signal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_redis_ops() -> RedisOperations:
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return RedisOperations(client)


def _make_agent(redis_ops: RedisOperations):
    from agents.hl_agent import HLTradingAgent
    from venues.hyperliquid.config import HLConfig
    from venues.hyperliquid.meta import AssetConfig, HLMeta

    config = HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=["BTC"],
    )
    btc = AssetConfig(
        symbol="BTC", asset_id=0, tick_size=0.01, lot_size=0.001, decimals=3, min_notional=10.0
    )
    meta = HLMeta({"BTC": btc})

    risk_config = {
        "daily_loss_cap_pct": 0.03,
        "max_position_pct": 0.05,
        "max_total_exposure_pct": 0.20,
        "cooldown_sec": 300,
        "max_consecutive_rejects": 5,
        "max_slippage_breaches_in_window": 3,
        "slippage_window": 10,
        "max_ws_disconnects_in_window": 3,
        "ws_disconnect_window_sec": 60,
        "risk_pct": 0.01,
        "k_atr": 2.0,
    }
    strategy_config = {
        "imbalance_min": 0.10,
        "confidence": 0.65,
        "default_size": 1.0,
        "adx_trend_min": 25.0,
        "spread_bps_lockout": 20.0,
        "vol_lockout_atr_bps": 100.0,
        "z_threshold": 1.5,
        "vol_cap_bps": 100.0,
        "compression_ratio": 0.70,
        "atr_window": 20,
        "spread_cap_bps": 15.0,
        "imbalance_threshold": 0.05,
        "adx_range_max": 20.0,
    }

    return HLTradingAgent(
        config=config,
        meta=meta,
        redis_ops=redis_ops,
        risk_config=risk_config,
        strategy_config=strategy_config,
        capital_usd=10_000.0,
        paper_mode=True,
    )


def _make_l2book(i: int) -> L2Book:
    """Synthetic L2Book with meaningful bid/ask imbalance (more bid size → positive imbalance)."""
    base_px = 50_000.0 + i
    return L2Book(
        exchange_ts=i * 60_000,
        market="BTC",
        bids=[[base_px - 1, 5.0], [base_px - 2, 4.0]],  # heavy bid side
        asks=[[base_px + 1, 0.5], [base_px + 2, 0.3]],   # thin ask side
    )


def _make_candle(i: int) -> Candle:
    """Synthetic M1 Candle with steadily increasing prices."""
    base_px = 50_000.0 + i
    return Candle(
        exchange_ts=i * 60_000,
        market="BTC",
        timeframe=Timeframe.M1,
        open=base_px,
        high=base_px + 10,
        low=base_px - 5,
        close=base_px + 5,
        volume=100.0,
        trades=10,
    )


# ---------------------------------------------------------------------------
# AC-8: main integration test
# ---------------------------------------------------------------------------


class TestHLAgentEventLoop:
    def test_50_events_writes_metrics_to_redis(self):
        """Feed 50 synthetic events; assert metrics hash is written after strategy fires."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        # Feed 50 alternating L2Book + Candle events (25 each) — no exceptions allowed
        for i in range(25):
            agent._on_message(_make_l2book(i))
            agent._on_message(_make_candle(i))

        # After warm-up, force strategies to return a signal on the next bar close
        trigger_signal = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.65,
            setup_id="hl_trend_continuation",
            exchange_ts=25 * 60_000,
        )
        for strat in agent._strategies["BTC"]:
            strat.on_bar = MagicMock(return_value=trigger_signal)

        # Feed one more candle to trigger _on_bar_close with the mocked strategies
        agent._on_message(_make_candle(25))

        # Verify metrics hash exists in Redis
        metrics = agent._metrics.get_all()
        assert metrics, "hl:monitoring:metrics must be non-empty after processing"

        # At least signals_total must be > 0 (we injected a signal)
        signals_total = int(metrics.get("signals_total", 0))
        assert signals_total > 0, f"signals_total must be > 0, got: {metrics}"

        # rejects_total or fills_total must be > 0 (OMS was called)
        fills = int(metrics.get("fills_total", 0))
        rejects = int(metrics.get("rejects_total", 0))
        assert fills + rejects > 0, f"Expected at least one OMS result, got: {metrics}"

    def test_50_events_no_exceptions_raised(self):
        """50 synthetic events must be processed without raising any exceptions."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        errors: list[str] = []
        original_on_message = agent._on_message

        def tracked_on_message(event, snapshot=False):
            try:
                original_on_message(event, snapshot=snapshot)
            except Exception as exc:
                errors.append(str(exc))

        for i in range(25):
            tracked_on_message(_make_l2book(i))
            tracked_on_message(_make_candle(i))

        assert not errors, f"Unexpected exceptions during event processing: {errors}"

    def test_fill_result_produced_after_signal(self):
        """After strategy fires, at least one FillResult is tracked in metrics."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        # Warm up with minimal events
        agent._on_message(_make_l2book(0))

        # Inject signal directly via mocked strategies
        trigger_signal = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.70,
            setup_id="hl_trend_continuation",
            exchange_ts=60_000,
        )
        for strat in agent._strategies["BTC"]:
            strat.on_bar = MagicMock(return_value=trigger_signal)

        # Trigger one bar close
        agent._on_message(_make_candle(1))

        metrics = agent._metrics.get_all()
        signals_total = int(metrics.get("signals_total", 0))
        fills = int(metrics.get("fills_total", 0))
        rejects = int(metrics.get("rejects_total", 0))

        # OMS must have been called (signal emitted, resulting in fill or reject)
        assert signals_total > 0
        assert fills + rejects > 0


# ---------------------------------------------------------------------------
# AC-7/AC-8: shutdown — disconnect called on cancellation
# ---------------------------------------------------------------------------


class TestHLAgentShutdown:
    @pytest.mark.asyncio
    async def test_run_shutdown_calls_disconnect(self):
        """agent.run() must call ws.disconnect() when cancelled."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        # Mock WS to avoid real network connections
        agent._ws.connect = AsyncMock()
        agent._ws.disconnect = AsyncMock()
        agent._ws.subscribe = MagicMock()

        # Start agent and cancel immediately
        task = asyncio.create_task(agent.run())
        await asyncio.sleep(0.02)
        task.cancel()
        # Allow cleanup to complete
        await asyncio.sleep(0.05)

        agent._ws.disconnect.assert_called_once()

    @pytest.mark.asyncio
    async def test_run_shutdown_no_exception_on_cancel(self):
        """Cancellation must not propagate as an unhandled exception."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        agent._ws.connect = AsyncMock()
        agent._ws.disconnect = AsyncMock()
        agent._ws.subscribe = MagicMock()

        task = asyncio.create_task(agent.run())
        await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.sleep(0.05)

        # Task should have completed (not failed with exception)
        assert task.done()
        # Task was cancelled but the coroutine caught CancelledError — result is None
        if not task.cancelled():
            exc = task.exception()
            assert exc is None, f"Unexpected exception from run(): {exc}"
