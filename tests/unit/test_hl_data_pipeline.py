"""Unit tests for HLDataPipelineAgent and HLMarketListSource."""

from __future__ import annotations

import ast
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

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

    def test_skew_ignores_candle_open_time(self):
        """Regression: Candle.exchange_ts is bar-OPEN time (up to one timeframe behind
        wall-clock). Feeding it into the skew EMA falsely pinned system:data_stale=1 and
        halted the whole HL chain. Candles must not drive skew detection."""
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()
        pipe._clock = SystemClock(ops)

        open_ms = int(time.time() * 1000) - 60_000  # bar opened ~60s ago (normal mid-minute)
        candle = Candle(
            exchange_ts=open_ms,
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

        assert pipe._clock.exchange_offset_ms() == 0
        assert ops.string_get(system_data_stale()) != "1"

    def test_skew_tracks_point_in_time_events(self):
        """Trade/L2Book exchange_ts are point-in-time and still drive skew detection."""
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()
        pipe._clock = SystemClock(ops)

        tr = Trade(
            exchange_ts=int(time.time() * 1000) - 300,
            market="BTC",
            side=Side.LONG,
            price=100.5,
            qty=0.1,
            trade_id="t1",
        )
        pipe._on_ws_event(tr, snapshot=False)

        assert pipe._clock.exchange_offset_ms() != 0

    def test_normal_feed_latency_does_not_trip_halt(self):
        """~1.2s WS transport latency (typical for HL) must not set data_stale=1."""
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()
        pipe._clock = SystemClock(ops)

        # Stamp exchange_ts relative to the CURRENT time at each emission (1.2s of
        # typical WS transport latency), not a single pre-loop `now`. Otherwise a
        # slow/saturated runner lets real time drift during the loop, ageing the
        # fixed-timestamp events past the 30s staleness threshold and flaking the
        # halt assertion (DOC-009 2026-07-14).
        for i in range(40):
            tr = Trade(
                exchange_ts=int(time.time() * 1000) - 1200,
                market="BTC",
                side=Side.LONG,
                price=100.5,
                qty=0.1,
                trade_id=f"t{i}",
            )
            pipe._on_ws_event(tr, snapshot=False)

        assert ops.string_get(system_data_stale()) != "1"

    def test_large_clock_skew_still_trips_halt(self):
        """A genuine multi-second offset must still halt — the gate stays meaningful."""
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp())
        pipe._initialize()
        pipe._clock = SystemClock(ops)

        now = int(time.time() * 1000)
        for i in range(80):
            tr = Trade(
                exchange_ts=now - 6000,
                market="BTC",
                side=Side.LONG,
                price=100.5,
                qty=0.1,
                trade_id=f"t{i}",
            )
            pipe._on_ws_event(tr, snapshot=False)

        assert ops.string_get(system_data_stale()) == "1"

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


class TestHLDataPipelineBackfill:
    """Startup candle backfill: replay recent 1m history through the feature engine
    so 5m/15m indicators are warm within seconds of a restart (not ~5h)."""

    def _pipe(self):
        client, ops = _redis_client_and_ops()
        gcfg = load_config()
        pipe = _TestHLDataPipeline(
            gcfg, _hl_config(), _meta(), client, raw_data_dir=tempfile.mkdtemp()
        )
        pipe._initialize()
        pipe._clock = SystemClock(ops)
        return pipe, ops

    def _backfiller_returning(self, candles):
        backfiller = MagicMock()
        backfiller.fetch.return_value = candles
        return backfiller

    def test_backfill_warms_5m_features_via_feature_engine(self):
        from tests.unit._helpers.hl_factories import make_candle

        pipe, ops = self._pipe()
        pipe._backfiller = self._backfiller_returning(
            [make_candle("BTC", ts_ms=60_000 * i, close=100.0 + (i % 7)) for i in range(130)]
        )

        pipe._backfill_features()

        raw = ops.string_get(hl_features("BTC"))
        assert raw is not None
        snap = json.loads(raw)
        assert snap["atr_5m"] is not None
        assert snap["ema21_5m"] is not None

    def test_backfill_does_not_write_streams_or_drive_skew(self):
        """Backfilled candles must reach ONLY the feature engine — never the stream
        writer (no phantom signals), the clock-skew gate, or the staleness halt."""
        from tests.unit._helpers.hl_factories import make_candle

        pipe, ops = self._pipe()
        pipe._backfiller = self._backfiller_returning(
            [make_candle("BTC", ts_ms=60_000 * i, close=100.0) for i in range(20)]
        )

        pipe._backfill_features()

        assert ops.stream_len(hl_stream("BTC", "candle")) == 0
        assert pipe._clock.exchange_offset_ms() == 0
        assert ops.string_get(system_data_stale()) != "1"

    def test_backfill_best_effort_on_fetch_failure(self):
        """A backfill fetch failure degrades to cold warmup — it must not raise."""
        pipe, _ops = self._pipe()
        backfiller = MagicMock()
        backfiller.fetch.side_effect = RuntimeError("info endpoint down")
        pipe._backfiller = backfiller

        pipe._backfill_features()  # must not raise

    def test_backfill_noop_when_backfiller_absent(self):
        pipe, ops = self._pipe()
        pipe._backfiller = None

        pipe._backfill_features()  # must not raise

        assert ops.string_get(hl_features("BTC")) is None

    # ---- HTF (4h/1d) backfill -------------------------------------------

    def _htf_backfiller(self, candles_1m, htf_map):
        """A backfiller whose fetch() returns 1m candles and fetch_interval()
        returns the candles for the requested HTF interval (from htf_map)."""
        backfiller = MagicMock()
        backfiller.fetch.return_value = candles_1m
        backfiller.fetch_interval.side_effect = (
            lambda symbol, interval, depth, now_ms: htf_map.get(interval, [])
        )
        return backfiller

    def test_backfill_seeds_1d_closed_candles_and_snapshot(self):
        """HTF backfill seeds hl:closed_candles:{sym}:1d and the 1d feature snapshot."""
        from redis_layer.keys import hl_closed_candles, hl_features_interval
        from tests.unit._helpers.hl_factories import make_candle

        pipe, ops = self._pipe()
        _1d = 86_400_000
        daily = [make_candle("BTC", ts_ms=_1d * i, close=100.0 + i) for i in range(300)]
        pipe._backfiller = self._htf_backfiller([], {"1d": daily, "4h": []})

        pipe._backfill_features()

        members = ops.sorted_set_range(hl_closed_candles("BTC", "1d"), "-inf", "+inf")
        assert len(members) == 300
        assert ops.string_get(hl_features_interval("BTC", "1d")) is not None

    def test_htf_backfill_best_effort_on_fetch_failure(self):
        """A fetch_interval failure degrades to cold warmup — never raises / halts."""
        pipe, ops = self._pipe()
        backfiller = MagicMock()
        backfiller.fetch.return_value = []
        backfiller.fetch_interval.side_effect = RuntimeError("info endpoint down")
        pipe._backfiller = backfiller

        pipe._backfill_features()  # must not raise

        assert ops.string_get(system_data_stale()) != "1"


def test_track_boundary_no_contracts_import():
    root = Path(__file__).resolve().parents[2] / "src"
    for rel in (
        "agents/hl_data_pipeline.py",
        "venues/hyperliquid/adapters.py",
        "venues/hyperliquid/backfill.py",
    ):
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
