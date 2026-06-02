"""TA-side feedback-read + confidence-gate tests (Story 213 / AGT-03).

HLTAAgent reads hl:risk:feedback:{symbol} at cycle start; a rejection within the
last 60s raises the effective confidence threshold by a config delta (bounded).
Sub-threshold strategy signals are dropped before publication.

The ">20% rejection-rate drop" success metric is a paper-trading observation, not a
unit assertion. The gate test below (a 0.59 signal dropped at threshold 0.60 but
published at 0.58) is the unit-level proxy for that back-pressure behavior.
"""

from __future__ import annotations

import json
import os
import sys
import time
from unittest.mock import MagicMock

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_ta_agent import HLTAAgent
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_risk_feedback, hl_signals
from redis_layer.operations import RedisOperations
from strategy.base import Signal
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


def _fresh_feedback(reason: str = "daily_loss", confidence: str = "0.6") -> dict:
    return {
        "reason": reason,
        "confidence": confidence,
        "ts_ms": str(int(time.time() * 1000)),
    }


@pytest.fixture
def global_config():
    return load_config()


def _agent(global_config) -> tuple[HLTAAgent, RedisOperations]:
    client, ops = _redis_client_and_ops()
    agent = HLTAAgent(global_config, _hl_config(["BTC"]), client, _strategy_config())
    agent._initialize()
    return agent, ops


class TestReadFeedbackThreshold:
    def test_no_feedback_returns_base(self, global_config):
        agent, _ = _agent(global_config)
        assert agent._read_feedback_threshold("BTC") == pytest.approx(0.58)

    def test_fresh_feedback_raises_threshold_by_delta(self, global_config):
        agent, ops = _agent(global_config)
        ops.hash_set(hl_risk_feedback("BTC"), _fresh_feedback())
        # base 0.58 + delta 0.02 = 0.60
        assert agent._read_feedback_threshold("BTC") == pytest.approx(0.60)

    def test_stale_feedback_falls_back_to_base(self, global_config):
        agent, ops = _agent(global_config)
        old_ts = str(int(time.time() * 1000) - 120_000)  # 120s in the past
        ops.hash_set(
            hl_risk_feedback("BTC"),
            {"reason": "daily_loss", "confidence": "0.6", "ts_ms": old_ts},
        )
        assert agent._read_feedback_threshold("BTC") == pytest.approx(0.58)

    def test_malformed_ts_falls_back_to_base(self, global_config):
        agent, ops = _agent(global_config)
        ops.hash_set(
            hl_risk_feedback("BTC"),
            {"reason": "daily_loss", "confidence": "0.6", "ts_ms": "not_a_number"},
        )
        assert agent._read_feedback_threshold("BTC") == pytest.approx(0.58)


class TestConfidenceGate:
    def test_sub_threshold_signal_dropped_when_feedback_fresh(self, global_config):
        """A 0.59 signal with a fresh daily_loss feedback (threshold 0.60) is dropped."""
        agent, ops = _agent(global_config)
        sig = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.59,
            setup_id="hl_test",
            exchange_ts=12345,
        )
        m = MagicMock()
        m.on_bar.return_value = sig
        agent._strategies["BTC"] = [m]
        ops.hash_set(hl_risk_feedback("BTC"), _fresh_feedback())
        ops.string_set(hl_features("BTC"), json.dumps(_sample_features(3000)), ttl=None)
        agent.run_cycle()
        assert ops.stream_len(hl_signals("BTC")) == 0

    def test_same_signal_published_without_feedback(self, global_config):
        """The same 0.59 signal is published when no feedback exists (threshold 0.58)."""
        agent, ops = _agent(global_config)
        sig = Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.59,
            setup_id="hl_test",
            exchange_ts=12345,
        )
        m = MagicMock()
        m.on_bar.return_value = sig
        agent._strategies["BTC"] = [m]
        ops.string_set(hl_features("BTC"), json.dumps(_sample_features(3000)), ttl=None)
        agent.run_cycle()
        assert ops.stream_len(hl_signals("BTC")) == 1
