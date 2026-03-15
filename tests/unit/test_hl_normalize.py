"""Regression tests for normalize_message — HL-PR-16 fix (Bug 3).

Bug: _normalize_trade only processes data[0]; N-1 trades in a batch are silently dropped.
Fix: normalize_message returns list[Trade] for the trades channel; _dispatch_message
     iterates and calls the callback once per trade.
"""
from __future__ import annotations

import pytest

from domain import Trade, Side
from venues.hyperliquid.normalize import normalize_message


def test_fix_normalize_trade_batch_returns_all_trades():
    """normalize_message must return all trades in a batch, not just the first."""
    raw = {
        "channel": "trades",
        "data": [
            {"coin": "BTC", "side": "B", "px": "50000.0", "sz": "0.01", "time": 1700000000000, "tid": 1},
            {"coin": "BTC", "side": "A", "px": "50001.0", "sz": "0.02", "time": 1700000001000, "tid": 2},
            {"coin": "BTC", "side": "B", "px": "49999.0", "sz": "0.03", "time": 1700000002000, "tid": 3},
        ],
    }
    events = normalize_message(raw)
    assert isinstance(events, list), f"Expected list, got {type(events).__name__}"
    assert len(events) == 3, f"Expected 3 trades, got {len(events)}"
    assert all(isinstance(e, Trade) for e in events)
    assert events[0].trade_id == "1"
    assert events[1].trade_id == "2"
    assert events[2].trade_id == "3"


def test_fix_normalize_single_trade_still_works():
    """Single-item batch must still return a list with one Trade."""
    raw = {
        "channel": "trades",
        "data": [
            {"coin": "ETH", "side": "A", "px": "2500.0", "sz": "0.1", "time": 1700000001000, "tid": 99},
        ],
    }
    events = normalize_message(raw)
    assert isinstance(events, list)
    assert len(events) == 1
    assert events[0].side == Side.SHORT


def test_fix_normalize_active_asset_ctx_roundtrip():
    """normalize_message must produce a valid OI event from activeAssetCtx channel.

    Confirms the normalizer already handles activeAssetCtx correctly — the only
    missing piece was the subscription in hl_agent.py (RC1 fix).
    """
    from domain.events import OI

    raw = {
        "channel": "activeAssetCtx",
        "data": {
            "coin": "BTC",
            "ctx": {
                "openInterest": "5000.0",
                "funding": "0.0001",
                "markPx": "50000.0",
                "oraclePx": "50001.0",
            },
        },
    }
    result = normalize_message(raw)
    assert isinstance(result, OI), f"Expected OI, got {type(result).__name__}"
    assert result.market == "BTC"
    assert result.open_interest == 5000.0
    assert result.funding_rate == 0.0001
    assert result.mark_px == 50000.0
    assert result.oracle_px == 50001.0


def test_fix_dispatch_calls_callback_per_trade():
    """_dispatch_message must call the callback once per trade in a batch."""
    from venues.hyperliquid.config import HLConfig
    from venues.hyperliquid.ws_client import HLWebSocketClient

    received = []
    config = HLConfig(
        mainnet_api="https://api.hyperliquid.xyz/info",
        testnet_api="https://api.hyperliquid-testnet.xyz/info",
        mainnet_ws="wss://api.hyperliquid.xyz/ws",
        testnet_ws="wss://api.hyperliquid-testnet.xyz/ws",
        testnet=True,
        symbols=["BTC"],
    )
    client = HLWebSocketClient(config, lambda e, snapshot=False: received.append(e))

    raw = {
        "channel": "trades",
        "data": [
            {"coin": "BTC", "side": "B", "px": "50000.0", "sz": "0.01", "time": 1700000000000, "tid": 10},
            {"coin": "BTC", "side": "A", "px": "50001.0", "sz": "0.02", "time": 1700000001000, "tid": 11},
        ],
    }
    client._dispatch_message(raw)

    assert len(received) == 2
    assert all(isinstance(e, Trade) for e in received)
