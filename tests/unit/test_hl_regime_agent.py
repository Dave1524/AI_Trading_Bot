"""Agent + key-contract tests for RegimeClassifierAgent (Story 231).

fakeredis + RedisOperations. Covers the key format, a writing cycle, the stale-cycle
no-op, change-detection, the start/stop heartbeat, and the HARD HL track boundary.
"""

from __future__ import annotations

import ast
import json
import os
import sys
import time
from pathlib import Path

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_regime_classifier_agent import RegimeClassifierAgent
from config.loader import load_config
from config.schema import RedisConfig
from redis_layer.client import RedisClient
from redis_layer.keys import (
    KEY_REGISTRY,
    hl_features,
    regime_current,
    system_data_stale,
    system_health,
)
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig

_ORACLE_PX = 50_000.0

_REGIME_CONFIG = {
    "adx_trend_min": 25.0,
    "adx_range_max": 20.0,
    "spread_bps_lockout": 20.0,
    "vol_lockout_atr_bps": 100.0,
    "vol_atr_percentile": 80.0,
    "regime_atr_window": 100,
    "regime_atr_min_samples": 20,
}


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


def _features(updated_ts_ms: int = 1000, *, adx: float = 15.0, atr_bps: float = 2.0) -> dict:
    return {
        "updated_ts_ms": updated_ts_ms,
        "adx_1m": adx,
        "atr_1m": atr_bps * _ORACLE_PX / 10_000.0,
        "oracle_px": _ORACLE_PX,
        "ema20_15m": 100.0,
        "spread_bps": 5.0,
    }


def _agent(ops_client: RedisClient, symbols: list[str] | None = None) -> RegimeClassifierAgent:
    return RegimeClassifierAgent(
        config=load_config(),
        hl_config=_hl_config(symbols),
        redis_client=ops_client,
        regime_config=_REGIME_CONFIG,
    )


class TestKeyContract:
    def test_regime_current_key_format(self):
        assert regime_current("BTC") == "hl:regime:current:BTC"

    def test_registry_entry(self):
        assert KEY_REGISTRY["hl:regime:current:{symbol}"] == "string"


class TestRunCycle:
    def test_cycle_writes_regime(self):
        client, ops = _redis_client_and_ops()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(system_data_stale(), "0")
        ops.string_set(hl_features("BTC"), json.dumps(_features(1000)), ttl=None)
        agent.run_cycle()

        raw = ops.string_get(regime_current("BTC"))
        assert raw is not None
        payload = json.loads(raw)
        assert payload["regime"] in {"TRENDING", "RANGE", "VOLATILE"}
        assert payload["symbol"] == "BTC"
        assert 0.0 <= payload["confidence"] <= 1.0

    def test_stale_cycle_writes_nothing(self):
        client, ops = _redis_client_and_ops()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(system_data_stale(), "1")
        ops.string_set(hl_features("BTC"), json.dumps(_features(1000)), ttl=None)
        agent.run_cycle()
        assert ops.string_get(regime_current("BTC")) is None

    def test_no_features_writes_nothing(self):
        client, ops = _redis_client_and_ops()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(system_data_stale(), "0")
        agent.run_cycle()
        assert ops.string_get(regime_current("BTC")) is None

    def test_change_detection_skips_unchanged(self):
        client, ops = _redis_client_and_ops()
        agent = _agent(client)
        agent._initialize()
        spy = _SpyClassifier()
        agent._classifiers["BTC"] = spy
        ops.string_set(system_data_stale(), "0")
        ops.string_set(hl_features("BTC"), json.dumps(_features(1000)), ttl=None)
        agent.run_cycle()
        agent.run_cycle()  # same updated_ts_ms — must be skipped
        assert spy.calls == 1

    def test_new_features_reclassify(self):
        client, ops = _redis_client_and_ops()
        agent = _agent(client)
        agent._initialize()
        spy = _SpyClassifier()
        agent._classifiers["BTC"] = spy
        ops.string_set(system_data_stale(), "0")
        ops.string_set(hl_features("BTC"), json.dumps(_features(1000)), ttl=None)
        agent.run_cycle()
        ops.string_set(hl_features("BTC"), json.dumps(_features(2000)), ttl=None)
        agent.run_cycle()
        assert spy.calls == 2


class TestHeartbeat:
    def test_start_publishes_heartbeat_then_stop_is_clean(self):
        client, ops = _redis_client_and_ops()
        agent = _agent(client)
        agent._initialize()  # starts the heartbeat thread
        try:
            assert _wait_for(lambda: ops.string_get(system_health("hl_regime")) is not None)
            payload = json.loads(ops.string_get(system_health("hl_regime")))
            assert payload["agent"] == "hl_regime"
        finally:
            agent.stop()  # stops the heartbeat without error


class _SpyClassifier:
    """Stand-in classifier counting classify() invocations; returns a RANGE decision."""

    def __init__(self) -> None:
        self.calls = 0

    def classify(self, features: dict):
        from strategy.regime_classifier import REGIME_RANGE, RegimeDecision

        self.calls += 1
        return RegimeDecision(
            regime=REGIME_RANGE, adx=15.0, atr_pct=2.0, atr_percentile=-1.0, confidence=0.3
        )


def _wait_for(predicate, timeout_sec: float = 2.0, poll_sec: float = 0.01) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(poll_sec)
    return predicate()


def test_track_boundary_no_contracts_import():
    """HARD HL rule: the agent must not import Polymarket `contracts`."""
    path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "agents"
        / "hl_regime_classifier_agent.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("contracts")
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "contracts"
