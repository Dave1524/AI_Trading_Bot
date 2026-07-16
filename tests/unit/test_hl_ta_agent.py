"""Unit tests for HLTAAgent, publish_signal price field, HLSignalSource."""

from __future__ import annotations

import ast
import json
import logging
import os
import sys
import time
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
from redis_layer.keys import (
    hl_executor_positions,
    hl_features,
    hl_risk_feedback,
    hl_signals,
    system_data_stale,
)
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


# --- Contrarian-direction threshold rule (Story 223 / AGT-06) ---


def _contrarian_config(
    *, base: float = 0.58, contrarian_delta: float = 0.05, feedback_delta: float = 0.02
):
    """GlobalConfig with explicit base / contrarian / feedback deltas for 223 tests."""
    cfg = load_config()
    cfg.risk.min_confidence_threshold = base
    cfg.risk.contrarian_signal_delta = contrarian_delta
    cfg.risk.risk_feedback_threshold_delta = feedback_delta
    cfg.risk.risk_feedback_threshold_cap = 0.10
    return cfg


def _seed_open_position(ops: RedisOperations, symbol: str, side: str) -> None:
    """Write hl:executor:positions JSON with one open position for `symbol`."""
    ops.string_set(
        hl_executor_positions(),
        json.dumps({symbol: {"side": side, "size": 1.0, "entry_px": 50000.0}}),
        ttl=None,
    )


def _run_with_signal(
    ops: RedisOperations,
    agent: HLTAAgent,
    sig: Signal,
    updated_ts_ms: int,
) -> None:
    """Drive one cycle with a single mock strategy that fires `sig`."""
    agent._strategies[sig.symbol] = [_mock_strategy(sig)]
    ops.string_set(
        hl_features(sig.symbol),
        json.dumps(_sample_features(updated_ts_ms)),
        ttl=None,
    )
    agent.run_cycle()


class TestRiskConfigContrarianField:
    def test_contrarian_signal_delta_default(self):
        from config.schema import RiskConfig

        assert RiskConfig().contrarian_signal_delta == pytest.approx(0.05)

    def test_loaded_config_has_contrarian_signal_delta(self):
        cfg = load_config()
        assert cfg.risk.contrarian_signal_delta == pytest.approx(0.05)


class TestHLTAReadOpenPositionSide:
    def test_returns_side_for_open_symbol(self):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            load_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        _seed_open_position(ops, "BTC", "LONG")
        assert agent._read_open_position_side("BTC") == "LONG"

    def test_short_side(self):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            load_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        _seed_open_position(ops, "BTC", "SHORT")
        assert agent._read_open_position_side("BTC") == "SHORT"

    def test_missing_key_returns_none(self):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            load_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        assert agent._read_open_position_side("BTC") is None

    def test_empty_dict_returns_none(self):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            load_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        ops.string_set(hl_executor_positions(), json.dumps({}), ttl=None)
        assert agent._read_open_position_side("BTC") is None

    def test_symbol_absent_returns_none(self):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            load_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        _seed_open_position(ops, "ETH", "LONG")
        assert agent._read_open_position_side("BTC") is None

    def test_missing_side_field_returns_none(self):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            load_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        ops.string_set(
            hl_executor_positions(),
            json.dumps({"BTC": {"size": 1.0, "entry_px": 50000.0}}),
            ttl=None,
        )
        assert agent._read_open_position_side("BTC") is None

    def test_malformed_json_returns_none(self):
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            load_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        ops.string_set(hl_executor_positions(), "{not json", ttl=None)
        assert agent._read_open_position_side("BTC") is None


class TestHLTAContrarianThresholdRule:
    """Story 223: raise the confidence gate when a candidate contradicts the open side.

    Base=0.58, contrarian_delta=0.05 → contrarian gate = 0.63.
    """

    def test_contradiction_under_gate_suppressed_and_logged(self, caplog):
        # (a) Open LONG; candidate SHORT at 0.60 (in [base, base+delta)) → suppressed + logged.
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        _seed_open_position(ops, "BTC", "LONG")
        with caplog.at_level(logging.INFO, logger="polyscalper.agents.hl_ta"):
            _run_with_signal(ops, agent, _signal("hl_ct", 0.60, Side.SHORT), 9100)
        assert ops.stream_len(hl_signals("BTC")) == 0
        records = [
            r
            for r in caplog.records
            if r.name == "polyscalper.agents.hl_ta"
            and r.levelno == logging.INFO
            and "Contrarian" in r.getMessage()
        ]
        assert len(records) == 1
        msg = records[0].getMessage()
        assert "contrarian_delta" in msg
        assert "0.05" in msg  # the delta, logged
        assert "0.63" in msg  # effective_threshold = base + contrarian_delta

    def test_agreement_at_base_published(self):
        # (b) Open LONG; candidate LONG at exactly base (0.58) → published (no bump).
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        _seed_open_position(ops, "BTC", "LONG")
        _run_with_signal(ops, agent, _signal("hl_agree", 0.58, Side.LONG), 9200)
        assert ops.stream_len(hl_signals("BTC")) == 1

    def test_contradiction_confident_enough_published(self):
        # (c) Open LONG; candidate SHORT at 0.65 (>= gate 0.63) → published (rule raises, not blocks).
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        _seed_open_position(ops, "BTC", "LONG")
        _run_with_signal(ops, agent, _signal("hl_strong", 0.65, Side.SHORT), 9300)
        assert ops.stream_len(hl_signals("BTC")) == 1
        _, fields = ops.stream_range(hl_signals("BTC"))[0]
        assert fields["setup_id"] == "hl_strong"

    def test_mirror_direction_short_open_long_candidate_suppressed(self, caplog):
        # (d) Mirror: open SHORT; candidate LONG at 0.60 → suppressed + logged (symmetric).
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        _seed_open_position(ops, "BTC", "SHORT")
        with caplog.at_level(logging.INFO, logger="polyscalper.agents.hl_ta"):
            _run_with_signal(ops, agent, _signal("hl_mirror", 0.60, Side.LONG), 9400)
        assert ops.stream_len(hl_signals("BTC")) == 0
        records = [
            r
            for r in caplog.records
            if r.name == "polyscalper.agents.hl_ta"
            and r.levelno == logging.INFO
            and "Contrarian" in r.getMessage()
        ]
        assert len(records) == 1
        assert "contrarian_delta" in records[0].getMessage()

    def test_no_open_position_no_bump(self):
        # (e) No open position; candidate at base (0.58) → published (gate stays at feedback threshold).
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        # No hl:executor:positions seeded.
        _run_with_signal(ops, agent, _signal("hl_nopos", 0.58, Side.SHORT), 9500)
        assert ops.stream_len(hl_signals("BTC")) == 1

    def test_stacking_guard_is_max_not_additive_suppressed(self, caplog):
        # (f) Feedback rejection (within 60s) AND contradicting open position.
        # base=0.58, feedback_delta=0.02, contrarian_delta=0.05 → gate = max = 0.63 (NOT 0.65).
        # Candidate at 0.62 is below 0.63 → suppressed.
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        _seed_open_position(ops, "BTC", "LONG")
        ops.hash_set(
            hl_risk_feedback("BTC"),
            {"reason": "x", "confidence": "0.6", "ts_ms": str(int(time.time() * 1000))},
        )
        with caplog.at_level(logging.INFO, logger="polyscalper.agents.hl_ta"):
            _run_with_signal(ops, agent, _signal("hl_stk_lo", 0.62, Side.SHORT), 9600)
        assert ops.stream_len(hl_signals("BTC")) == 0
        records = [
            r
            for r in caplog.records
            if r.name == "polyscalper.agents.hl_ta"
            and r.levelno == logging.INFO
            and "Contrarian" in r.getMessage()
        ]
        assert len(records) == 1
        # effective_threshold is the max (0.63), never the additive 0.65.
        assert "0.63" in records[0].getMessage()

    def test_stacking_guard_is_max_not_additive_published(self):
        # (f cont.) Candidate at 0.64 is >= max gate 0.63 but BELOW an additive 0.65 gate.
        # It MUST publish — proving the gate is max(...), not base+feedback+contrarian.
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        _seed_open_position(ops, "BTC", "LONG")
        ops.hash_set(
            hl_risk_feedback("BTC"),
            {"reason": "x", "confidence": "0.6", "ts_ms": str(int(time.time() * 1000))},
        )
        _run_with_signal(ops, agent, _signal("hl_stk_hi", 0.64, Side.SHORT), 9700)
        assert ops.stream_len(hl_signals("BTC")) == 1
        _, fields = ops.stream_range(hl_signals("BTC"))[0]
        assert fields["setup_id"] == "hl_stk_hi"

    def test_stacking_guard_boundary_at_max_gate_published(self):
        # (f cont.) Candidate exactly at the max gate (0.63) publishes (gate is `< effective`, so == passes).
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        _seed_open_position(ops, "BTC", "LONG")
        ops.hash_set(
            hl_risk_feedback("BTC"),
            {"reason": "x", "confidence": "0.6", "ts_ms": str(int(time.time() * 1000))},
        )
        _run_with_signal(ops, agent, _signal("hl_stk_eq", 0.63, Side.SHORT), 9800)
        assert ops.stream_len(hl_signals("BTC")) == 1

    def test_non_contrarian_drop_is_silent(self, caplog):
        # A below-gate candidate that AGREES with the open side is dropped silently
        # (normal feedback/confidence gate), with no Contrarian INFO log.
        client, ops = _redis_client_and_ops()
        agent = HLTAAgent(
            _contrarian_config(), _hl_config(["BTC"]), client, _strategy_config()
        )
        agent._initialize()
        _seed_open_position(ops, "BTC", "LONG")
        with caplog.at_level(logging.INFO, logger="polyscalper.agents.hl_ta"):
            # Candidate LONG at 0.50 < base 0.58 → dropped by the plain gate, no bump.
            _run_with_signal(ops, agent, _signal("hl_silent", 0.50, Side.LONG), 9900)
        assert ops.stream_len(hl_signals("BTC")) == 0
        contrarian_records = [
            r
            for r in caplog.records
            if r.name == "polyscalper.agents.hl_ta"
            and r.levelno == logging.INFO
            and "Contrarian" in r.getMessage()
        ]
        assert contrarian_records == []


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

    def test_signal_source_can_skip_existing_backlog_on_cold_start(self):
        _, ops = _redis_client_and_ops()
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.5,
                setup_id="old",
                exchange_ts=1,
            ),
        )

        src = HLSignalSource(ops, ["BTC"], skip_existing=True)
        assert src.get_signals() == []

        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.SHORT,
                size=1.0,
                confidence=0.7,
                setup_id="new",
                exchange_ts=2,
            ),
        )
        out = src.get_signals()
        assert len(out) == 1
        assert out[0].setup_id == "new"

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


# --- M1: zero-kernel-change property ---


class TestM1ZeroKernelProperty:
    """Prove that enabling/disabling a strategy is config-only — no TA-agent edit.

    After the M1 kernel refactor, HLTAAgent._initialize() calls build_enabled(config)
    instead of hardcoding a class list. This test verifies that:

      1. strategies_enabled=[A, B] → _initialize() wires exactly A and B per symbol.
      2. strategies_enabled=[A] → _initialize() wires only A (B is absent).
      3. strategies_enabled=[] → _initialize() wires an empty list (no strategies).

    No change to src/agents/hl_ta_agent.py is needed between cases — only the config
    dict changes. This is the zero-kernel-change criterion.
    """

    def test_default_enabled_strategies(self, global_config):
        """The default run_hl config enables the live fee-surviving strategies.

        Book state as of 2026-07-16:
        - hl_trend_continuation PAUSED 2026-06-20 (net-negative bleeder).
        - hl_abrupte_ontsnapping PRUNED 2026-06-23 (net-neg at every interval).
        - hl_onderbreking PRUNED 2026-06-23 (NO-GO A2 — fails OOS + bear at 1d).
        - hl_ewmac ADDED 2026-06-23 (B1 GO @ 1d — net-of-12bps, non-negative bear proxy).
        - hl_mean_reversion SUSPENDED 2026-07-14 (B3 — live PF 0.59, net −$1,419, no 1d path).
        - hl_breakout REMOVED 2026-07-14 (B8a — dead config, allocator-inactive since WI-5).
        - hl_v_reversal PARKED 2026-07-16 (dead at 1h under both target rules; 4h KEEP-3R
          pocket adjudicated bull-window mirage; FAILED the 07-08 daily gate read).
        Default set is the validated structural book + the EWMAC trend sleeve.
        """
        import strategy.plugins  # noqa: F401 — ensures registry is populated
        from scripts.run_hl import _DEFAULT_STRATEGY_CONFIG  # type: ignore[import]

        enabled = _DEFAULT_STRATEGY_CONFIG.get("strategies_enabled", [])
        assert set(enabled) == {
            "hl_range_reversion",
            "hl_ewmac",
        }

    def test_config_change_changes_initialized_strategies(self, global_config):
        """Wiring two setup_ids in config → agent has exactly those two strategies."""
        import strategy.plugins  # noqa: F401
        from strategy.base import BaseStrategy, Signal
        from strategy.registry import register
        from strategy.meta import StrategyMeta

        # Register two fresh throwaway strategies under unique IDs for this test.
        for sid in ("hl_zkp_alpha", "hl_zkp_beta"):
            try:
                @register(StrategyMeta(
                    setup_id=sid,
                    display_name=sid,
                    family="test",
                    valid_regimes=("trending",),
                    capital_pct=0.10,
                    management_profile_key=sid,
                ))
                class _S(BaseStrategy):
                    def on_bar(self, features: dict) -> Signal | None:
                        return None
            except ValueError:
                pass  # already registered from a prior test run in the same session

        cfg_both = {"strategies_enabled": ["hl_zkp_alpha", "hl_zkp_beta"]}
        cfg_one = {"strategies_enabled": ["hl_zkp_alpha"]}
        cfg_none: dict = {}

        client, _ = _redis_client_and_ops()
        for cfg, expected_count in [(cfg_both, 2), (cfg_one, 1), (cfg_none, 0)]:
            agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, cfg)
            agent._initialize()
            actual = agent._strategies.get("BTC", [])
            assert len(actual) == expected_count, (
                f"Config {cfg!r}: expected {expected_count} strategies, got {len(actual)}"
            )

    def test_adding_strategy_to_config_adds_it_to_agent_without_kernel_edit(
        self, global_config
    ):
        """Zero-kernel proof: enable hl_v_reversal by config → agent uses it; no code change.

        This test captures the exact criterion: before M1 you would have had to edit
        hl_ta_agent.py to add a strategy. After M1, this test passes with no agent
        code change — only config['strategies_enabled'] grows by one entry.
        """
        import strategy.plugins  # noqa: F401 — registers all four plugins

        # Three strategies (old hardcoded set).
        cfg_three = {
            "strategies_enabled": [
                "hl_trend_continuation",
                "hl_mean_reversion",
                "hl_breakout",
            ]
        }
        # Four strategies (V-Reversal added by config alone).
        cfg_four = {
            "strategies_enabled": [
                "hl_trend_continuation",
                "hl_mean_reversion",
                "hl_breakout",
                "hl_v_reversal",
            ]
        }

        client, _ = _redis_client_and_ops()
        agent_three = HLTAAgent(global_config, _hl_config(["BTC"]), client, cfg_three)
        agent_three._initialize()

        agent_four = HLTAAgent(global_config, _hl_config(["BTC"]), client, cfg_four)
        agent_four._initialize()

        strats_three = agent_three._strategies["BTC"]
        strats_four = agent_four._strategies["BTC"]

        assert len(strats_three) == 3
        assert len(strats_four) == 4

        # The extra strategy is the V-Reversal plugin (no TA-agent edit needed).
        ids_four = {type(s).__name__ for s in strats_four}
        assert "VReversalStrategy" in ids_four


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
