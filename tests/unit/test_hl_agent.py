"""Unit tests for HLTradingAgent — AC-4, AC-6, AC-9.

Tests use mocked strategies/feature engine so no real Redis WS connection.
"""

from __future__ import annotations

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import pytest
import fakeredis

from unittest.mock import MagicMock
from config.schema import RedisConfig
from domain.types import Side
from execution.oms import FillResult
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


def _make_default_configs() -> tuple[dict, dict]:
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
    return risk_config, strategy_config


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
    risk_config, strategy_config = _make_default_configs()

    return HLTradingAgent(
        config=config,
        meta=meta,
        redis_ops=redis_ops,
        risk_config=risk_config,
        strategy_config=strategy_config,
        capital_usd=10_000.0,
        paper_mode=True,
    )


# ---------------------------------------------------------------------------
# AC-9: kill switch active → OMS returns filled=False, reject_reason="kill_switch"
# ---------------------------------------------------------------------------


class TestKillSwitchBlocks:
    def test_kill_switch_active_oms_rejects(self):
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        # Activate kill switch
        agent._kill_switch.activate("unit_test")

        signal = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.65,
            setup_id="hl_trend_continuation",
            exchange_ts=1_000_000,
        )
        result = agent._oms.submit(signal)

        assert result.filled is False
        assert result.reject_reason == "kill_switch"

    def test_kill_switch_inactive_oms_proceeds(self):
        """With kill switch inactive, OMS should proceed past gate 1."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        assert not agent._kill_switch.is_active()

        signal = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=0.0,
            confidence=0.65,
            setup_id="hl_trend_continuation",
            exchange_ts=1_000_000,
        )
        # OMS will proceed past kill switch gate; will reject for another reason
        result = agent._oms.submit(signal)
        assert result.reject_reason != "kill_switch"


# ---------------------------------------------------------------------------
# AC-4: ATR=None → compute_size returns 0.0 → OMS submits size=0.0 → rejects
# ---------------------------------------------------------------------------


class TestAtrWarmup:
    def test_compute_size_atr_none_returns_zero(self):
        """compute_size with ATR=None must return 0.0."""
        from risk.hl_sizing import compute_size

        signal = MagicMock()
        signal.price = 50_000.0

        size = compute_size(signal, 10_000.0, None, {"risk_pct": 0.01, "k_atr": 2.0, "max_position_pct": 0.05})
        assert size == 0.0

    def test_on_bar_close_atr_none_submits_size_zero(self):
        """When atr_1m=None in feature snapshot, signal.size is set to 0.0 before OMS submit."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        # Make strategy return a signal
        dummy_signal = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,  # placeholder — will be overridden
            confidence=0.65,
            setup_id="hl_trend_continuation",
            exchange_ts=1_000_000,
        )
        for strat in agent._strategies["BTC"]:
            strat.on_bar = MagicMock(return_value=dummy_signal)

        # Feature snapshot with atr_1m=None (ATR warmup not complete)
        agent._feature_engine.get_snapshot = MagicMock(return_value={
            "symbol": "BTC",
            "atr_1m": None,
            "mark_px": 50_000.0,
            "oracle_px": 50_000.0,
            "updated_ts_ms": 1_000_000,
        })

        submitted_sizes: list[float] = []

        def capture_submit(signal, **kwargs):
            submitted_sizes.append(signal.size)
            return FillResult(filled=False, fill_px=None, size=0.0, reject_reason="min_notional")

        agent._oms.submit = capture_submit

        agent._on_bar_close("BTC")

        assert len(submitted_sizes) > 0, "OMS.submit must have been called"
        assert all(s == 0.0 for s in submitted_sizes), (
            f"All submitted sizes should be 0.0 when ATR=None, got: {submitted_sizes}"
        )


# ---------------------------------------------------------------------------
# AC-6: circuit_breaker tripped → kill_switch.activate() called
# ---------------------------------------------------------------------------


class TestCircuitBreakerActivatesKillSwitch:
    def test_circuit_breaker_trip_activates_kill_switch(self):
        """When OMS returns reject_reason=circuit_breaker, kill switch is activated."""
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        # Ensure kill switch starts inactive
        assert not agent._kill_switch.is_active()

        # Trip the circuit breaker by recording consecutive rejects
        for _ in range(6):  # max_consecutive_rejects=5
            agent._circuit_breaker.record_reject()
        assert agent._circuit_breaker.is_tripped()

        # Inject a signal via mock strategy + mock features
        dummy_signal = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.65,
            setup_id="hl_trend_continuation",
            exchange_ts=1_000_000,
        )
        for strat in agent._strategies["BTC"]:
            strat.on_bar = MagicMock(return_value=dummy_signal)

        agent._feature_engine.get_snapshot = MagicMock(return_value={
            "symbol": "BTC",
            "atr_1m": 100.0,
            "mark_px": 50_000.0,
            "oracle_px": 50_000.0,
            "updated_ts_ms": 1_000_000,
        })

        # Process bar close — OMS gate 5 will detect tripped CB
        agent._on_bar_close("BTC")

        # Kill switch must be activated as a result
        assert agent._kill_switch.is_active()


# ---------------------------------------------------------------------------
# AC-2: paper_mode=True by default; live mode raises NotImplementedError
# ---------------------------------------------------------------------------


class TestPaperModeDefault:
    def test_agent_paper_mode_true_by_default(self):
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)
        assert agent._paper_mode is True

    def test_live_mode_raises_not_implemented(self):
        from agents.hl_agent import HLTradingAgent
        from venues.hyperliquid.config import HLConfig
        from venues.hyperliquid.meta import HLMeta

        config = HLConfig(
            mainnet_api="http://mainnet",
            testnet_api="http://testnet",
            mainnet_ws="ws://mainnet",
            testnet_ws="ws://testnet",
            testnet=True,
            symbols=["BTC"],
        )
        meta = HLMeta({})
        redis_ops = _make_redis_ops()
        risk_config, strategy_config = _make_default_configs()

        with pytest.raises(NotImplementedError):
            HLTradingAgent(
                config=config,
                meta=meta,
                redis_ops=redis_ops,
                risk_config=risk_config,
                strategy_config=strategy_config,
                paper_mode=False,
            )

    def test_execution_router_live_raises(self):
        from execution.router import ExecutionRouter
        router = ExecutionRouter({"paper_mode": False})
        with pytest.raises(NotImplementedError):
            router.get_adapter()


# ---------------------------------------------------------------------------
# Snapshot filtering: snapshot=True events must NOT be written to Redis stream
# ---------------------------------------------------------------------------


class TestSnapshotFiltering:
    def test_fix_snapshot_trade_not_written_to_stream(self):
        """Snapshot trades (snapshot=True) must not be written to hl:stream:{symbol}:trade.

        Regression test for: _on_message ignoring snapshot flag causing stale
        exchange_ts values to flood the trade stream on every WS reconnect.
        """
        from domain import Trade, Side
        from redis_layer.keys import hl_stream

        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        trade = Trade(
            exchange_ts=1_000_000,  # intentionally old ts
            market="BTC",
            side=Side.LONG,
            price=50_000.0,
            qty=0.01,
            trade_id="snap_trade_001",
        )

        agent._on_message(trade, snapshot=True)

        entries = redis_ops._r.xrange(hl_stream("BTC", "trade"))
        assert len(entries) == 0, "Snapshot trade must not be written to the stream"

    def test_fix_live_trade_written_to_stream(self):
        """Live trades (snapshot=False) must be written to hl:stream:{symbol}:trade."""
        from domain import Trade, Side
        from redis_layer.keys import hl_stream

        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        trade = Trade(
            exchange_ts=1_700_000_000_000,  # fresh ts
            market="BTC",
            side=Side.LONG,
            price=50_000.0,
            qty=0.01,
            trade_id="live_trade_001",
        )

        agent._on_message(trade, snapshot=False)

        entries = redis_ops._r.xrange(hl_stream("BTC", "trade"))
        assert len(entries) == 1, "Live trade must be written to the stream"


# ---------------------------------------------------------------------------
# RC1 fix: run() must subscribe to activeAssetCtx for each symbol
# ---------------------------------------------------------------------------


class TestActiveAssetCtxSubscription:
    def test_fix_agent_subscribes_to_active_asset_ctx(self):
        """run() must register activeAssetCtx subscription (RC1 fix).

        Before the fix: _ws._subscriptions only has l2Book, trades, candle.
        After the fix:  activeAssetCtx is also present, enabling OI events.
        """
        import asyncio
        from unittest.mock import AsyncMock

        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        # Mock connect so no real WS connection is attempted
        agent._ws.connect = AsyncMock()
        # Activate kill switch so the main loop exits immediately after subscribing
        agent._kill_switch.activate("test")

        asyncio.run(agent.run())

        topics = {sub["type"] for sub in agent._ws._subscriptions}
        assert "activeAssetCtx" in topics, (
            f"Missing activeAssetCtx subscription — oracle/OI/funding will never arrive. Got: {topics}"
        )


# ---------------------------------------------------------------------------
# BUG-2 regression: SystemClock must be wired in _on_message
# ---------------------------------------------------------------------------


class TestSystemClockWired:
    def test_fix_clock_attribute_exists_on_agent(self):
        """HLTradingAgent must expose a _clock attribute (SystemClock).

        Regression for BUG-2: SystemClock was never instantiated in the agent,
        meaning system:data_stale was never updated on exchange clock skew.
        """
        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)
        assert hasattr(agent, "_clock"), (
            "HLTradingAgent must have a _clock (SystemClock) attribute"
        )

    def test_fix_on_message_sets_data_stale_on_large_skew(self):
        """_on_message must call SystemClock.update_from_exchange so that
        system:data_stale is written when clock skew exceeds the threshold.

        Regression for BUG-2: nothing called SystemClock → staleness gate silent.
        """
        from domain.events import L2Book

        redis_ops = _make_redis_ops()
        agent = _make_agent(redis_ops)

        # Feed an event with an ancient exchange_ts (epoch=1ms) → skew >> 500ms
        ancient_l2 = L2Book(
            exchange_ts=1,  # 1 ms since epoch — current offset ≈ 1.7 trillion ms
            market="BTC",
            bids=[[50_000.0, 1.0]],
            asks=[[50_001.0, 1.0]],
        )
        agent._on_message(ancient_l2, snapshot=False)

        stale = redis_ops._r.get("system:data_stale")
        assert stale == "1", (
            "system:data_stale must be '1' when clock skew is detected; "
            "SystemClock not wired in _on_message"
        )


# ---------------------------------------------------------------------------
# Mode D: fully decomposed pipeline — monolith health shell only
# ---------------------------------------------------------------------------


class TestModeDRiskExecutor:
    def test_use_risk_executor_requires_use_ta_agent(self):
        from agents.hl_agent import HLTradingAgent
        from venues.hyperliquid.config import HLConfig
        from venues.hyperliquid.meta import HLMeta

        redis_ops = _make_redis_ops()
        risk_config, strategy_config = _make_default_configs()
        config = HLConfig(
            mainnet_api="http://mainnet",
            testnet_api="http://testnet",
            mainnet_ws="ws://mainnet",
            testnet_ws="ws://testnet",
            testnet=True,
            symbols=["BTC"],
        )
        meta = HLMeta({})
        with pytest.raises(ValueError, match="use_risk_executor"):
            HLTradingAgent(
                config=config,
                meta=meta,
                redis_ops=redis_ops,
                risk_config=risk_config,
                strategy_config=strategy_config,
                use_pipeline=True,
                use_ta_agent=False,
                use_risk_executor=True,
            )

    def test_mode_d_skips_oms_and_risk_stack(self):
        from agents.hl_agent import HLTradingAgent, _KillSwitchReader
        from venues.hyperliquid.config import HLConfig
        from venues.hyperliquid.meta import AssetConfig, HLMeta

        redis_ops = _make_redis_ops()
        risk_config, strategy_config = _make_default_configs()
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
        agent = HLTradingAgent(
            config=config,
            meta=meta,
            redis_ops=redis_ops,
            risk_config=risk_config,
            strategy_config=strategy_config,
            capital_usd=10_000.0,
            paper_mode=True,
            use_pipeline=True,
            use_ta_agent=True,
            use_risk_executor=True,
        )
        assert agent._oms is None
        assert agent._risk_limits is None
        assert agent._circuit_breaker is None
        assert agent._pre_trade_validator is None
        assert isinstance(agent._kill_switch, _KillSwitchReader)


# ---------------------------------------------------------------------------
# BUG-3 regression: run_hl.py --testnet must default to False
# ---------------------------------------------------------------------------


class TestRunHlTestnetDefault:
    def test_fix_run_hl_testnet_default_false(self):
        """run_hl.py --testnet must default to False so YAML config is respected.

        Regression for BUG-3: default=True forces testnet even when YAML has
        testnet: false, making it impossible to run mainnet from CLI.
        """
        import re
        import pathlib

        src = pathlib.Path(__file__).parents[2] / "scripts" / "run_hl.py"
        text = src.read_text()
        m = re.search(
            r'add_argument\(\s*["\']--testnet["\'].*?default\s*=\s*(\w+)',
            text,
            re.DOTALL,
        )
        assert m is not None, "--testnet argument not found in scripts/run_hl.py"
        assert m.group(1) == "False", (
            f"--testnet must default to False (found: default={m.group(1)}); "
            "BUG-3: YAML testnet: false is ignored when CLI always overrides to True"
        )
