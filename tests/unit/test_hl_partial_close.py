"""Executor ``partial_close`` — the genuinely new Slice C capability.

A partial close reduces ``pos.size`` by the fraction, realizes PnL on the
closed fraction, writes a partial-exit fact to the trade log, and keeps the
remainder under management. It PRESERVES the ACTIVE/TRAILING sub-state — never
``lifecycle = PARTIAL_EXIT``, which would re-arm the breakeven guard
(``lifecycle != TRAILING``) and disturb the trail.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent, _OpenPosition
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from execution.lifecycle import TradeLifecycle
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_manual_intent, hl_manual_intent_ack, hl_trade_log
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig


def _redis() -> tuple[RedisClient, RedisOperations]:
    import fakeredis

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client, RedisOperations(client)


def _hl_config() -> HLConfig:
    return HLConfig(
        mainnet_api="http://m", testnet_api="http://t", mainnet_ws="ws://m",
        testnet_ws="ws://t", testnet=True, symbols=["BTC"],
    )


def _agent(client: RedisClient) -> HLExecutorAgent:
    return HLExecutorAgent(
        load_config(), _hl_config(), client, {"risk_pct": 0.01, "k_atr": 2.0},
        capital_usd=10_000.0,
    )


def _open_long(
    agent: HLExecutorAgent,
    ops: RedisOperations,
    lifecycle: TradeLifecycle = TradeLifecycle.TRAILING,
    mark: float = 50_200.0,
) -> _OpenPosition:
    pos = _OpenPosition(
        symbol="BTC", side=Side.LONG, size=0.5, entry_px=50_000.0,
        stop_loss_px=50_010.0, target_px=50_500.0, lifecycle=lifecycle,
        filled_ts=1_700_000.0, atr_at_entry=100.0, r_distance=250.0,
        trade_id="hl_BTC_1", peak_mark_px=50_200.0,
    )
    agent._open_positions["BTC"] = pos
    agent._journal.open(
        pos.trade_id, "BTC", Side.LONG, entry_px=pos.entry_px,
        entry_ts_ms=1_700_000_000, capital_usd=10_000.0,
    )
    agent._open_trade_ids["BTC"] = pos.trade_id
    ops.string_set(hl_features("BTC"), json.dumps({"mark_px": mark}))
    return pos


def test_partial_close_reduces_size_and_realizes_fraction() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _open_long(agent, ops)

    assert agent.partial_close("BTC", 0.5) is True

    assert pos.size == 0.25
    # PnL realized on the CLOSED fraction only: (50_200 - 50_000) * 0.25 = 50.
    assert agent._realized_pnl_usd == 50.0


def test_partial_close_short_realizes_signed_pnl() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _open_long(agent, ops, mark=49_800.0)
    pos.side = Side.SHORT

    agent.partial_close("BTC", 0.5)

    # SHORT: (entry - exit) * closed = (50_000 - 49_800) * 0.25 = 50.
    assert agent._realized_pnl_usd == 50.0


def test_partial_close_preserves_trailing_substate() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _open_long(agent, ops, lifecycle=TradeLifecycle.TRAILING)

    agent.partial_close("BTC", 0.25)

    assert pos.lifecycle == TradeLifecycle.TRAILING  # never PARTIAL_EXIT
    assert pos.stop_loss_px == 50_010.0  # trail anchor untouched


def test_partial_close_remainder_still_managed() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _open_long(agent, ops)

    agent.partial_close("BTC", 0.5)

    assert agent._open_positions.get("BTC") is pos
    assert agent._journal.is_open(pos.trade_id)  # MAE/MFE keeps sampling
    # The remainder still exits through the normal engine path.
    agent._close_position("BTC", 50_300.0, "target_hit", "")
    assert "BTC" not in agent._open_positions
    assert agent._realized_pnl_usd == 50.0 + (50_300.0 - 50_000.0) * 0.25


def test_partial_close_writes_partial_fact_without_closing_log() -> None:
    client, ops = _redis()
    agent = _agent(client)
    _open_long(agent, ops)

    agent.partial_close("BTC", 0.5)

    log = ops.hash_get(hl_trade_log("hl_BTC_1"))
    assert log["partial_exit_reason"] == "manual_close"
    assert log["partial_exit_pct"] == "0.5"
    assert log["partial_exit_size"] == "0.25"
    assert log["partial_exit_px"] == "50200.0"
    assert float(log["partial_realized_r"]) == 0.8  # (50_200-50_000)/250
    assert log["remaining_size"] == "0.25"
    assert int(log["partial_exit_ts"]) > 0
    # The trade is NOT closed: no exit_reason / terminal lifecycle written.
    assert "exit_reason" not in log
    assert log.get("lifecycle_state") != TradeLifecycle.FULL_EXIT.value


def test_partial_close_invalid_pct_is_noop() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _open_long(agent, ops)

    for pct in (0.0, 1.0, 1.5, -0.5):
        assert agent.partial_close("BTC", pct) is False
    assert pos.size == 0.5
    assert agent._realized_pnl_usd == 0.0


def test_partial_close_without_mark_is_noop() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _open_long(agent, ops)
    client._client.delete(hl_features("BTC"))

    assert agent.partial_close("BTC", 0.5) is False
    assert pos.size == 0.5


def test_partial_close_via_intent_stream() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _open_long(agent, ops)
    agent._intent_last_ids["BTC"] = "0-0"
    ops.stream_add(
        hl_manual_intent("BTC"),
        {"intent_id": "p1", "action": "partial_close", "pct": "0.25"},
    )

    agent._consume_manual_intents()

    assert pos.size == 0.375
    ack = ops.hash_get(hl_manual_intent_ack("BTC"))
    assert ack["status"] == "applied"
    assert ack["intent_id"] == "p1"
