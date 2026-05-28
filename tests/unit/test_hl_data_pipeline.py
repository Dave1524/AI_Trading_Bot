"""Unit tests for HLDataPipelineAgent, HLMarketListSource, HLTradingAgent dual-mode."""

from __future__ import annotations

import ast
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from adapters.interfaces import MarketListSource
from agents.hl_data_pipeline import HLDataPipelineAgent
from config.loader import load_config
from config.schema import RedisConfig
from domain import Candle, L2Book, Trade
from domain.clock import SystemClock
from domain.types import Side, Timeframe
from features.online import OnlineFeatureEngine
from redis_layer.client import RedisClient
from redis_layer.keys import hl_bar_close, hl_features, hl_stream, system_data_stale, system_health
from redis_layer.operations import RedisOperations
from strategy.base import Signal
from venues.hyperliquid.adapters import HLMarketListSource
from venues.hyperliquid.config import HLConfig
from venues.hyperliquid.meta import AssetConfig, HLMeta
from storage.raw_writer import RawWriter
from venues.hyperliquid.stream_writer import StreamWriter


def _redis_client_and_ops() -> tuple[RedisClient, RedisOperations]:
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _redis_ops() -> RedisOperations:
    _, ops = _redis_client_and_ops()
    return ops


def _hl_config(symbols: list[str] | None = None) -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=symbols or ["BTC"],
    )


def _meta() -> HLMeta:
    btc = AssetConfig(
        symbol="BTC",
        asset_id=0,
        tick_size=0.01,
        lot_size=0.001,
        decimals=3,
        min_notional=10.0,
    )
    return HLMeta({"BTC": btc})


class _TestHLDataPipeline(HLDataPipelineAgent):
    """Pipeline without live WS thread (tests call _on_ws_event directly)."""

    def _initialize(self) -> None:
        self._stream_writer = StreamWriter(self.redis_ops)
        self._feature_engine = OnlineFeatureEngine(self.redis_ops)
        self._tmpdir = tempfile.mkdtemp()
        self._raw_writer = RawWriter(self._tmpdir, self.redis_ops)
        self._clock = SystemClock(None)
        self._last_event_ts = 0.0
        self._ws_stop = threading.Event()
        self._ws = None
        self._ws_thread = None
        self._heartbeat.start()


def _risk_and_strategy_cfg() -> tuple[dict, dict]:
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
        "pre_trade_min_fields": 5,
        "pre_trade_blocking": False,
    }
    return risk_config, strategy_config


def test_hl_bar_close_key():
    assert hl_bar_close("BTC") == "hl:bar_close:BTC"


class TestHLMarketListSource:
    def test_get_active_ids(self):
        cfg = _hl_config(symbols=["BTC", "ETH"])
        src = HLMarketListSource(cfg)
        assert src.get_active_ids() == ["BTC", "ETH"]

    def test_protocol_compliance(self):
        cfg = _hl_config(symbols=["BTC"])
        assert isinstance(HLMarketListSource(cfg), MarketListSource)


class TestHLDataPipelineAgent:
    def test_on_ws_event_writes_stream_and_features(self):
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()

        book = L2Book(
            exchange_ts=1_700_000_000_000,
            market="BTC",
            bids=[[100.0, 1.0]],
            asks=[[101.0, 1.0]],
        )
        pipe._on_ws_event(book, snapshot=False)

        assert ops.stream_len(hl_stream("BTC", "l2book")) >= 1
        assert ops.string_get(hl_features("BTC")) is not None

        tr = Trade(
            exchange_ts=1_700_000_000_001,
            market="BTC",
            side=Side.LONG,
            price=100.5,
            qty=0.1,
            trade_id="t1",
        )
        pipe._on_ws_event(tr, snapshot=False)
        assert ops.stream_len(hl_stream("BTC", "trade")) >= 1

    def test_staleness_check(self):
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()
        pipe._last_event_ts = time.time() - 31.0
        pipe._check_staleness()
        assert ops.string_get(system_data_stale()) == "1"
        pipe._last_event_ts = time.time() - 1.0
        pipe._check_staleness()
        assert ops.string_get(system_data_stale()) == "0"
        pipe._last_event_ts = 0.0
        ops.string_set(system_data_stale(), "1")
        pipe._check_staleness()
        assert ops.string_get(system_data_stale()) == "1"

    def test_staleness_clears_after_fresh_ws_event(self):
        """Stale → new domain event updates _last_event_ts → next _check_staleness sets fresh."""
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()
        pipe._last_event_ts = time.time() - 31.0
        pipe._check_staleness()
        assert ops.string_get(system_data_stale()) == "1"
        book = L2Book(
            exchange_ts=1_700_000_000_000,
            market="BTC",
            bids=[[100.0, 1.0]],
            asks=[[101.0, 1.0]],
        )
        pipe._on_ws_event(book, snapshot=False)
        pipe._check_staleness()
        assert ops.string_get(system_data_stale()) == "0"

    def test_bar_close_publishes_pubsub(self):
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()
        pubsub = ops._r.pubsub()
        pubsub.subscribe(hl_bar_close("BTC"))
        pubsub.get_message(timeout=0.5)
        pubsub.get_message(timeout=0.5)

        candle = Candle(
            exchange_ts=1_700_000_000_000,
            market="BTC",
            timeframe=Timeframe.M1,
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.5,
            volume=10.0,
            trades=5,
        )
        pipe._on_ws_event(candle, snapshot=False)

        msg = pubsub.get_message(timeout=2.0)
        assert msg is not None
        assert msg["type"] == "message"
        ch = msg["channel"]
        if isinstance(ch, bytes):
            ch = ch.decode()
        assert ch == hl_bar_close("BTC")

    def test_feature_snapshot_matches_standalone_engine(self):
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        book = L2Book(
            exchange_ts=1_700_000_000_000,
            market="BTC",
            bids=[[100.0, 1.0]],
            asks=[[101.0, 1.0]],
        )
        candle = Candle(
            exchange_ts=1_700_000_000_000,
            market="BTC",
            timeframe=Timeframe.M1,
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.5,
            volume=10.0,
            trades=5,
        )
        eng = OnlineFeatureEngine(ops)
        eng.on_event(book)
        eng.on_event(candle)
        expected = eng.get_snapshot("BTC")

        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()
        pipe._on_ws_event(book, snapshot=False)
        pipe._on_ws_event(candle, snapshot=False)
        actual = pipe._feature_engine.get_snapshot("BTC")
        for snap in (actual, expected):
            snap.pop("updated_ts_ms", None)
        assert actual == expected

    def test_heartbeat_key_while_running(self):
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())

        def _run() -> None:
            pipe.start()

        t = threading.Thread(target=_run, daemon=True)
        t.start()
        time.sleep(1.5)
        hb = ops.string_get(system_health("hl_data_pipeline"))
        assert hb is not None
        assert "hl_data_pipeline" in hb
        pipe._shutdown_event.set()
        t.join(timeout=15.0)


class TestHLTradingAgentDualMode:
    def test_mode_a_has_data_components(self):
        from agents.hl_agent import HLTradingAgent

        ops = _redis_ops()
        risk_c, strat_c = _risk_and_strategy_cfg()
        agent = HLTradingAgent(
            config=_hl_config(),
            meta=_meta(),
            redis_ops=ops,
            risk_config=risk_c,
            strategy_config=strat_c,
            use_pipeline=False,
        )
        assert agent._ws is not None
        assert agent._feature_engine is not None
        assert agent._stream_writer is not None
        assert agent._clock is not None

    def test_mode_b_skips_data_components(self):
        from agents.hl_agent import HLTradingAgent

        ops = _redis_ops()
        risk_c, strat_c = _risk_and_strategy_cfg()
        agent = HLTradingAgent(
            config=_hl_config(),
            meta=_meta(),
            redis_ops=ops,
            risk_config=risk_c,
            strategy_config=strat_c,
            use_pipeline=True,
        )
        assert agent._ws is None
        assert agent._feature_engine is None
        assert agent._stream_writer is None
        assert agent._clock is None

    def test_mode_b_on_bar_close_reads_redis_features(self):
        from agents.hl_agent import HLTradingAgent

        ops = _redis_ops()
        risk_c, strat_c = _risk_and_strategy_cfg()
        agent = HLTradingAgent(
            config=_hl_config(),
            meta=_meta(),
            redis_ops=ops,
            risk_config=risk_c,
            strategy_config=strat_c,
            use_pipeline=True,
        )
        snap = {"symbol": "BTC", "mark_px": 100.0, "oracle_px": 100.0, "atr_1m": 1.0}
        ops.string_set(hl_features("BTC"), json.dumps(snap))
        sig = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.99,
            setup_id="test_setup",
            exchange_ts=1,
        )
        with patch.object(agent._strategies["BTC"][0], "on_bar", return_value=sig):
            with patch("agents.hl_agent.publish_signal") as pub:
                agent._on_bar_close("BTC")
                assert pub.called


def test_track_boundary_no_contracts_import():
    root = Path(__file__).resolve().parents[2] / "src"
    for rel in ("agents/hl_data_pipeline.py", "venues/hyperliquid/adapters.py"):
        src = (root / rel).read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.module and node.module.split(".")[0] == "contracts":
                    pytest.fail(f"{rel} imports contracts: {ast.dump(node)}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] == "contracts":
                        pytest.fail(f"{rel} imports contracts")
