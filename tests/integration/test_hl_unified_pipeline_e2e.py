"""Unified Agents Phase 5: HL fully decomposed pipeline (signal → risk → executor).

Uses fakeredis only — no live WebSocket. Validates Redis handoffs match production keys.
"""

from __future__ import annotations

import json
import os
import sys
import time

import fakeredis
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent
from agents.hl_risk_agent import HLRiskAgent
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_risk_approved
from redis_layer.operations import RedisOperations
from strategy.base import Signal, publish_signal
from venues.hyperliquid.config import HLConfig


def _redis() -> tuple[RedisClient, RedisOperations]:
    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _hl_config() -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=["BTC"],
    )


def _risk_config() -> dict:
    return {
        "daily_loss_cap_pct": 0.03,
        # Phase 0 re-cohered cap stack (leverage multiples of capital): a genuinely
        # risk-based 1%/3x position is ~$30k notional, which the old 0.05/0.20
        # backstops would reject downstream. See test_hl_phase0_sizing.py.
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


def _btc_features() -> dict:
    return {
        "symbol": "BTC",
        "updated_ts_ms": 1_700_000_000_000,
        "mark_px": 50_000.0,
        "oracle_px": 50_000.0,
        # ATR large enough vs price that compute_size * mark_px >= PaperSim min_notional (~10 USD).
        "atr_1m": 1.0,
        "spread_bps": 5.0,
        "l2_imbalance": 0.15,
        "ofi": 0.0,
        "depth_bid_50bps": 1.0,
        "depth_ask_50bps": 1.0,
        "funding_rate": 0.0,
        "open_interest": 1.0,
    }


@pytest.mark.integration
def test_hl_signal_risk_executor_paper_fill_chain():
    client, ops = _redis()
    gcfg = load_config()
    hl_cfg = _hl_config()
    risk_c = _risk_config()
    strat_c = _strategy_config()

    ops.string_set(hl_features("BTC"), json.dumps(_btc_features()))

    # Initialize executor before any risk_approved entries land so its cold-start
    # cursor seeds to "0-0" (otherwise it would seek past the test signal).
    executor = HLExecutorAgent(
        config=gcfg,
        hl_config=hl_cfg,
        redis_client=client,
        risk_config=risk_c,
        capital_usd=10_000.0,
        db=None,
    )
    executor._initialize()

    risk = HLRiskAgent(
        config=gcfg,
        hl_config=hl_cfg,
        redis_client=client,
        risk_config=risk_c,
        strategy_config=strat_c,
        capital_usd=10_000.0,
    )
    risk._initialize()

    publish_signal(
        ops,
        Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.9,
            setup_id="hl_e2e_unified",
            exchange_ts=int(time.time() * 1000),
        ),
    )

    risk.run_cycle()

    assert ops.stream_len(hl_risk_approved("BTC")) >= 1

    executor.run_cycle()

    keys = ops.keys_scan("hl:trade_log:*", count=50)
    assert keys, "expected at least one hl:trade_log hash"
    sample = ops.hash_get(keys[0])
    assert sample.get("symbol") == "BTC"
    assert sample.get("reject_reason") in ("", None)
    assert float(sample.get("fill_px") or 0) > 0
