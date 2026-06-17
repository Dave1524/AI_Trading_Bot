"""Risk-side feedback-write tests for the Risk → TA A2A loop (Story 213 / AGT-03).

On every Risk rejection, HLRiskAgent writes hl:risk:feedback:{symbol} with
{reason, confidence, ts_ms} and a 300s TTL. On the approval path it writes nothing.
Mirrors the reject-path setups in tests/unit/test_hl_risk_agent.py.
"""

from __future__ import annotations

import json
import os
import sys
import time
from unittest.mock import patch

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_risk_agent import HLRiskAgent
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_features,
    hl_risk_feedback,
)
from redis_layer.operations import RedisOperations
from strategy.base import Signal, publish_signal
from venues.hyperliquid.config import HLConfig


def _redis() -> tuple[RedisClient, RedisOperations]:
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


def _risk_config(**overrides: float | int) -> dict:
    base = {
        "daily_loss_cap_pct": 0.03,
        # Phase 0 re-cohered cap stack (leverage multiples of capital) — a genuinely
        # risk-based 1%/3x position is ~$30k notional. See test_hl_phase0_sizing.py.
        "max_position_pct": 3.0,
        "max_total_exposure_pct": 6.0,
        "cooldown_sec": 300,
        "max_consecutive_rejects": 5,
        "max_slippage_breaches_in_window": 3,
        "slippage_window": 10,
        "max_ws_disconnects_in_window": 3,
        "ws_disconnect_window_sec": 60,
        "risk_pct": 0.01,
        "k_atr": 2.0,
    }
    base.update(overrides)
    return base


def _strategy_config(**overrides: object) -> dict:
    base = {
        "imbalance_min": 0.10,
        "confidence": 0.65,
        "default_size": 1.0,
        "pre_trade_min_fields": 5,
        "pre_trade_blocking": False,
    }
    base.update(overrides)
    return base


def _features(ts: int = 1_000_000, atr: float | None = 100.0, **extra: object) -> dict:
    d = {
        "updated_ts_ms": ts,
        "mark_px": 50_000.0,
        "oracle_px": 50_000.0,
        "atr_1m": atr,
    }
    d.update(extra)
    return d


def _publish_btc(ops: RedisOperations, confidence: float = 0.65) -> None:
    publish_signal(
        ops,
        Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=confidence,
            setup_id="s1",
            exchange_ts=333,
        ),
    )


@pytest.fixture
def global_config():
    return load_config()


class TestRiskFeedbackWrite:
    def test_pre_trade_block_writes_feedback(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(pre_trade_min_fields=9, pre_trade_blocking=True),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        _publish_btc(ops)
        agent.run_cycle()

        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "pre_trade_block"
        assert fb.get("confidence") == "0.65"
        assert int(fb["ts_ms"]) > 0
        ttl = ops._r.ttl(hl_risk_feedback("BTC"))
        assert 0 < ttl <= 300

    def test_daily_loss_writes_feedback(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_executor_realized_pnl(), "-310", ttl=None)
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        _publish_btc(ops)
        agent.run_cycle()

        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "daily_loss"
        assert fb.get("confidence") == "0.65"
        assert int(fb["ts_ms"]) > 0

    def test_position_size_writes_feedback(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features(atr=1.0)), ttl=None)
        _publish_btc(ops)
        with patch("agents.hl_risk_agent.compute_size_from_stop", return_value=10.0):
            agent.run_cycle()

        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "position_size"
        assert fb.get("confidence") == "0.65"

    def test_exposure_writes_feedback(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(max_total_exposure_pct=0.20),
            _strategy_config(),
        )
        agent._initialize()
        heavy = {"BTC": {"side": "LONG", "size": 100.0, "entry_px": 50_000.0}}
        ops.string_set(hl_executor_positions(), json.dumps(heavy), ttl=None)
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        _publish_btc(ops)
        agent.run_cycle()

        fb = ops.hash_get(hl_risk_feedback("BTC"))
        assert fb.get("reason") == "exposure"
        assert fb.get("confidence") == "0.65"

    def test_approval_path_writes_no_feedback(self, global_config):
        client, ops = _redis()
        agent = HLRiskAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            _strategy_config(),
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_features()), ttl=None)
        publish_signal(
            ops,
            Signal(
                symbol="BTC",
                side=Side.LONG,
                size=1.0,
                confidence=0.65,
                setup_id="hl_trend_continuation",
                exchange_ts=111,
            ),
        )
        agent.run_cycle()
        # Approved → feedback key absent.
        assert ops.hash_get(hl_risk_feedback("BTC")) == {}
