"""Unit tests for HLTAAgent, publish_signal price field, HLSignalSource."""

from __future__ import annotations

import ast
import json
import logging
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from adapters.interfaces import SignalSource
from agents.hl_ta_agent import HLTAAgent
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_signals, system_data_stale
from redis_layer.operations import RedisOperations
from strategy.base import Signal, publish_signal
from redis_layer.stream_utils import exclusive_stream_start
from venues.hyperliquid.adapters import HLSignalSource
from venues.hyperliquid.config import HLConfig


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


def _strategy_config() -> dict:
    return {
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


def _sample_features(updated_ts_ms: int = 1000, **extra: object) -> dict:
    base = {
        "updated_ts_ms": updated_ts_ms,
        "mark_px": 50000.0,
        "oracle_px": 50000.0,
        "spread_bps": 5.0,
        "atr_1m": 100.0,
        "atr_5m": 200.0,
    }
    base.update(extra)
    return base


@pytest.fixture
def global_config():
    return load_config()


# --- TA Agent tests ---


class TestHLTAAgent:
    def test_ta_agent_no_features_no_signal(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        agent.run_cycle()
        assert ops.stream_len(hl_signals("BTC")) == 0

    def test_ta_agent_skips_already_processed(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        mock = MagicMock()
        mock.on_bar.return_value = None
        agent._strategies["BTC"] = [mock]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(1000)), ttl=None
        )
        agent.run_cycle()
        agent.run_cycle()
        assert mock.on_bar.call_count == 1

    def test_ta_agent_evaluates_on_new_features(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        mock = MagicMock()
        mock.on_bar.return_value = None
        agent._strategies["BTC"] = [mock]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(1000)), ttl=None
        )
        agent.run_cycle()
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(2000)), ttl=None
        )
        agent.run_cycle()
        assert mock.on_bar.call_count == 2

    def test_ta_agent_abstains_when_data_stale(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        mock = MagicMock()
        mock.on_bar.return_value = None
        agent._strategies["BTC"] = [mock]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(1000)), ttl=None
        )
        ops.string_set(system_data_stale(), "1")
        agent.run_cycle()
        # Fail-safe HALT: gate returns before evaluating strategies or marking processed.
        assert mock.on_bar.call_count == 0
        assert ops.stream_len(hl_signals("BTC")) == 0
        assert agent._last_processed_ts["BTC"] == 0

    def test_ta_agent_publishes_signal_to_stream(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        sig = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.9,
            setup_id="hl_test",
            exchange_ts=12345,
        )
        mock_strategy = MagicMock()
        mock_strategy.on_bar.return_value = sig
        agent._strategies["BTC"] = [mock_strategy]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(3000)), ttl=None
        )
        agent.run_cycle()
        entries = ops.stream_range(hl_signals("BTC"))
        assert len(entries) == 1
        _, fields = entries[0]
        mock_strategy.on_bar.assert_called_once()
        assert fields.get("setup_id") == "hl_test"
        assert fields.get("side") == "LONG"
        assert float(fields.get("confidence", 0)) == pytest.approx(0.9)
        assert "price" in fields

    def test_ta_agent_enriches_price_from_features(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        sig = Signal(
            symbol="BTC",
            side=Side.SHORT,
            size=1.0,
            confidence=0.8,
            setup_id="hl_px_test",
            exchange_ts=99,
        )
        m = MagicMock()
        m.on_bar.return_value = sig
        agent._strategies["BTC"] = [m]
        ops.string_set(
            hl_features("BTC"),
            json.dumps(_sample_features(4000, mark_px=50000.0)),
            ttl=None,
        )
        agent.run_cycle()
        _, fields = ops.stream_range(hl_signals("BTC"))[0]
        assert float(fields["price"]) == pytest.approx(50000.0)

    def test_ta_agent_no_compute_size(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        captured: list[Signal] = []

        def capture_pub(ro, s: Signal) -> None:
            captured.append(s)
            publish_signal(ro, s)

        sig = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.7,
            setup_id="hl_sz",
            exchange_ts=1,
        )
        m = MagicMock()
        m.on_bar.return_value = sig
        agent._strategies["BTC"] = [m]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(5000)), ttl=None
        )
        with patch("agents.hl_ta_agent.publish_signal", side_effect=capture_pub):
            with patch("risk.hl_sizing.compute_size") as mock_cs:
                agent.run_cycle()
                mock_cs.assert_not_called()
        assert len(captured) == 1
        assert captured[0].size == pytest.approx(1.0)

    def test_ta_agent_multiple_symbols(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC", "ETH"]), client, _strategy_config()
        )
        agent._initialize()
        btc_m = MagicMock()
        btc_m.on_bar.return_value = None
        eth_m = MagicMock()
        eth_m.on_bar.return_value = None
        agent._strategies["BTC"] = [btc_m]
        agent._strategies["ETH"] = [eth_m]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(6000)), ttl=None
        )
        ops.string_set(
            hl_features("ETH"), json.dumps(_sample_features(7000)), ttl=None
        )
        agent.run_cycle()
        assert btc_m.on_bar.call_count == 1
        assert eth_m.on_bar.call_count == 1

    def test_ta_agent_strategies_are_stateful(self, global_config):
        from strategy import BreakoutStrategy

        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        bo = BreakoutStrategy(_strategy_config())
        agent._strategies["BTC"] = [bo]
        for i in range(25):
            ops.string_set(
                hl_features("BTC"),
                json.dumps(
                    _sample_features(
                        8000 + i,
                        atr_5m=150.0 + i,
                        l2_imbalance=0.2,
                    )
                ),
                ttl=None,
            )
            agent.run_cycle()
        assert len(bo._atr_history) > 0

    def test_ta_agent_cycle_interval(self, global_config):
        client, _ = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        assert agent._get_cycle_interval_sec() == 1.0


# --- Signal prioritization (Story 212 / AGT-02) ---


def _signal(setup_id: str, confidence: float, side: Side = Side.LONG) -> Signal:
    return Signal(
        symbol="BTC",
        side=side,
        size=1.0,
        confidence=confidence,
        setup_id=setup_id,
        exchange_ts=12345,
    )


def _mock_strategy(signal: Signal | None) -> MagicMock:
    m = MagicMock()
    m.on_bar.return_value = signal
    return m


class TestHLTASignalPrioritization:
    def test_only_highest_confidence_published(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        agent._strategies["BTC"] = [
            _mock_strategy(_signal("hl_low", 0.6)),
            _mock_strategy(_signal("hl_high", 0.9)),
            _mock_strategy(_signal("hl_mid", 0.75)),
        ]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(3000)), ttl=None
        )
        agent.run_cycle()
        assert ops.stream_len(hl_signals("BTC")) == 1
        _, fields = ops.stream_range(hl_signals("BTC"))[0]
        assert fields["setup_id"] == "hl_high"
        assert float(fields["confidence"]) == pytest.approx(0.9)

    def test_tie_break_alphabetical_setup_id(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        agent._strategies["BTC"] = [
            _mock_strategy(_signal("hl_zzz", 0.8)),
            _mock_strategy(_signal("hl_aaa", 0.8)),
        ]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(3100)), ttl=None
        )
        agent.run_cycle()
        assert ops.stream_len(hl_signals("BTC")) == 1
        _, fields = ops.stream_range(hl_signals("BTC"))[0]
        assert fields["setup_id"] == "hl_aaa"

    def test_suppressed_signals_logged_at_info(self, global_config, caplog):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        agent._strategies["BTC"] = [
            _mock_strategy(_signal("hl_winner", 0.9)),
            _mock_strategy(_signal("hl_loser", 0.6)),
        ]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(3200)), ttl=None
        )
        with caplog.at_level(logging.INFO, logger="polyscalper.agents.hl_ta"):
            agent.run_cycle()
        assert ops.stream_len(hl_signals("BTC")) == 1
        suppression_records = [
            r
            for r in caplog.records
            if r.name == "polyscalper.agents.hl_ta"
            and r.levelno == logging.INFO
            and "hl_loser" in r.getMessage()
        ]
        assert len(suppression_records) == 1
        msg = suppression_records[0].getMessage()
        assert "hl_loser" in msg  # suppressed setup_id
        assert "hl_winner" in msg  # winning setup_id
        assert "0.30" in msg  # confidence delta (0.9 - 0.6)

    def test_single_signal_unchanged(self, global_config, caplog):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        agent._strategies["BTC"] = [_mock_strategy(_signal("hl_solo", 0.7))]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(3300)), ttl=None
        )
        with caplog.at_level(logging.INFO, logger="polyscalper.agents.hl_ta"):
            agent.run_cycle()
        assert ops.stream_len(hl_signals("BTC")) == 1
        suppression_records = [
            r
            for r in caplog.records
            if r.name == "polyscalper.agents.hl_ta" and r.levelno == logging.INFO
        ]
        assert suppression_records == []

    def test_no_signals_no_publish(self, global_config):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            global_config, _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        agent._strategies["BTC"] = [
            _mock_strategy(None),
            _mock_strategy(None),
        ]
        ops.string_set(
            hl_features("BTC"), json.dumps(_sample_features(3400)), ttl=None
        )
        agent.run_cycle()
        assert ops.stream_len(hl_signals("BTC")) == 0


# --- publish_signal ---


class TestPublishSignalPrice:
    def test_publish_signal_includes_price(self):
        _, ops = _redis_client_and_ops()
        s = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.6,
            setup_id="x",
            exchange_ts=100,
        )
        s.price = 50000.0  # type: ignore[attr-defined]
        publish_signal(ops, s)
        entries = ops.stream_range(hl_signals("BTC"))
        assert entries
        assert float(entries[0][1]["price"]) == pytest.approx(50000.0)


# --- HLSignalSource ---


class TestHLSignalSource:
    def test_signal_source_protocol_compliance(self):
        _, ops = _redis_client_and_ops()
        src = HLSignalSource(ops, ["BTC"])
        assert isinstance(src, SignalSource)

    def test_signal_source_returns_new_signals_only(self):
        _, ops = _redis_client_and_ops()
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.5,
                setup_id="a",
                exchange_ts=1,
            ),
        )
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.SHORT,
                size=1.0,
                confidence=0.6,
                setup_id="b",
                exchange_ts=2,
            ),
        )
        src = HLSignalSource(ops, ["BTC"])
        first = src.get_signals()
        assert len(first) == 2
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.7,
                setup_id="c",
                exchange_ts=3,
            ),
        )
        second = src.get_signals()
        assert len(second) == 1
        assert second[0].setup_id == "c"

    def test_signal_source_maps_fields(self):
        _, ops = _redis_client_and_ops()
        s = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.88,
            setup_id="map_me",
            exchange_ts=999000,
        )
        s.price = 42.5  # type: ignore[attr-defined]
        publish_signal(ops, s)
        out = HLSignalSource(ops, ["BTC"]).get_signals()
        assert len(out) == 1
        u = out[0]
        assert u.venue == "hyperliquid"
        assert u.symbol == "BTC"
        assert u.direction == "LONG"
        assert u.confidence == pytest.approx(0.88)
        assert u.price == pytest.approx(42.5)
        assert u.setup_id == "map_me"
        assert u.timestamp_ms == 999000


class TestExclusiveStreamStart:
    def test_exclusive_stream_start_helper(self):
        assert exclusive_stream_start("0-0") == "0-0"
        assert exclusive_stream_start("1700-0") == "1700-1"
        assert exclusive_stream_start("1700-3") == "1700-4"


# --- Track boundary ---


def test_track_boundary_hl_ta_agent():
    root = Path(__file__).resolve().parents[2]
    path = root / "src" / "agents" / "hl_ta_agent.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert not mod.startswith("contracts"), f"forbidden import: {mod}"
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "contracts", "forbidden import: contracts"
