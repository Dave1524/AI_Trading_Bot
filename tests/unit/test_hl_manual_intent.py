"""Executor manual-intent consumer (Phase 3 Slice C write path).

The executor is the SINGLE consumer of ``hl:manual_intent:{symbol}`` — it
validates each intent inline via the HLRiskLimits-backed gate, applies it, and
writes an ack (applied / rejected + reason) the UI renders as a ToastAck.
Consumption runs REGARDLESS of the kill switch so close-during-halt works; the
gate enforces risk-reducing-only while halted.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent, _OpenPosition
from config.loader import load_config
from config.schema import RedisConfig
from domain.decision_vocabulary import ReasonCode, reason_code_for_exit
from domain.types import Side
from execution.lifecycle import TradeLifecycle
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_features,
    hl_manual_intent,
    hl_manual_intent_ack,
    hl_trade_log,
)
from redis_layer.operations import RedisOperations
from risk.hl_kill_switch import HLKillSwitch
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


def _agent(client: RedisClient, risk_config: dict | None = None) -> HLExecutorAgent:
    return HLExecutorAgent(
        load_config(), _hl_config(), client,
        risk_config or {"risk_pct": 0.01, "k_atr": 2.0},
        capital_usd=10_000.0,
    )


def _position(**overrides: object) -> _OpenPosition:
    base: dict[str, object] = dict(
        symbol="BTC", side=Side.LONG, size=0.5, entry_px=50_000.0,
        stop_loss_px=49_750.0, target_px=50_500.0, lifecycle=TradeLifecycle.ACTIVE,
        filled_ts=1_700_000.0, atr_at_entry=100.0, r_distance=250.0,
        trade_id="hl_BTC_1", peak_mark_px=50_200.0,
    )
    base.update(overrides)
    return _OpenPosition(**base)  # type: ignore[arg-type]


def _setup(
    ops: RedisOperations,
    agent: HLExecutorAgent,
    pos: _OpenPosition | None = None,
    mark: float | None = 50_200.0,
) -> None:
    if pos is not None:
        agent._open_positions["BTC"] = pos
        agent._open_trade_ids["BTC"] = pos.trade_id
    if mark is not None:
        ops.string_set(hl_features("BTC"), json.dumps({"mark_px": mark}))
    agent._intent_last_ids["BTC"] = "0-0"


def _send(ops: RedisOperations, fields: dict[str, str]) -> None:
    ops.stream_add(hl_manual_intent("BTC"), fields)


def _ack(ops: RedisOperations) -> dict[str, str]:
    return ops.hash_get(hl_manual_intent_ack("BTC"))


def test_manual_close_maps_to_exit_manual_code() -> None:
    assert reason_code_for_exit("manual_close") is ReasonCode.EXIT_MANUAL


def test_close_intent_applied_and_acked() -> None:
    client, ops = _redis()
    agent = _agent(client)
    _setup(ops, agent, _position())
    _send(ops, {"intent_id": "i1", "action": "close"})

    agent._consume_manual_intents()

    assert "BTC" not in agent._open_positions
    assert agent._realized_pnl_usd == (50_200.0 - 50_000.0) * 0.5
    log = ops.hash_get(hl_trade_log("hl_BTC_1"))
    assert log["exit_reason"] == "manual_close"
    assert log["lifecycle_state"] == TradeLifecycle.FULL_EXIT.value
    ack = _ack(ops)
    assert ack["intent_id"] == "i1"
    assert ack["status"] == "applied"


def test_malformed_intent_rejected_with_ack() -> None:
    client, ops = _redis()
    agent = _agent(client)
    _setup(ops, agent, _position())
    _send(ops, {"intent_id": "i2", "action": "self_destruct"})

    agent._consume_manual_intents()

    assert "BTC" in agent._open_positions  # untouched
    ack = _ack(ops)
    assert ack["status"] == "rejected"
    assert ack["reason"] == "malformed"


def test_stop_widen_rejected_by_default() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position()
    _setup(ops, agent, pos)
    _send(ops, {"intent_id": "i3", "action": "adjust_stop", "stop_px": "49000"})

    agent._consume_manual_intents()

    assert pos.stop_loss_px == 49_750.0  # unchanged
    ack = _ack(ops)
    assert ack["status"] == "rejected"
    assert ack["reason"] == "stop_widen_blocked"


def test_stop_tighten_applied() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position()
    _setup(ops, agent, pos)
    _send(ops, {"intent_id": "i4", "action": "adjust_stop", "stop_px": "49900"})

    agent._consume_manual_intents()

    assert pos.stop_loss_px == 49_900.0
    assert _ack(ops)["status"] == "applied"
    # The tightened stop reaches the trade-log hash for dashboard visibility.
    assert ops.hash_get(hl_trade_log("hl_BTC_1"))["stop_loss_px"] == "49900.0"


def test_close_accepted_while_kill_switch_active() -> None:
    client, ops = _redis()
    agent = _agent(client)
    _setup(ops, agent, _position())
    agent._kill_switch = HLKillSwitch(ops)
    agent._kill_switch.activate("test_halt")
    _send(ops, {"intent_id": "i5", "action": "close"})

    agent._consume_manual_intents()

    assert "BTC" not in agent._open_positions
    assert _ack(ops)["status"] == "applied"


def test_widen_rejected_while_halted_even_when_knob_allows() -> None:
    client, ops = _redis()
    agent = _agent(
        client, {"risk_pct": 0.01, "k_atr": 2.0, "manual_stop_widen_allowed": True}
    )
    pos = _position()
    _setup(ops, agent, pos)
    agent._kill_switch = HLKillSwitch(ops)
    agent._kill_switch.activate("test_halt")
    _send(ops, {"intent_id": "i6", "action": "adjust_stop", "stop_px": "49000"})

    agent._consume_manual_intents()

    assert pos.stop_loss_px == 49_750.0
    ack = _ack(ops)
    assert ack["status"] == "rejected"
    assert ack["reason"] == "halted_risk_reducing_only"


def test_stop_breakeven_applied_and_trails() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position()  # ACTIVE, atr 100 → BE = entry + 0.1*ATR = 50_010
    _setup(ops, agent, pos)
    _send(ops, {"intent_id": "i7", "action": "stop_breakeven"})

    agent._consume_manual_intents()

    assert pos.stop_loss_px == 50_010.0
    assert pos.lifecycle == TradeLifecycle.TRAILING
    assert _ack(ops)["status"] == "applied"


def test_stop_breakeven_rejected_when_stop_already_beyond() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position(lifecycle=TradeLifecycle.TRAILING, stop_loss_px=50_100.0)
    _setup(ops, agent, pos)
    _send(ops, {"intent_id": "i8", "action": "stop_breakeven"})

    agent._consume_manual_intents()

    assert pos.stop_loss_px == 50_100.0
    ack = _ack(ops)
    assert ack["status"] == "rejected"
    assert ack["reason"] == "already_beyond_breakeven"


def test_adjust_target_applied_and_clear() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position()
    _setup(ops, agent, pos)
    _send(ops, {"intent_id": "i9", "action": "adjust_target", "target_px": "51000"})
    agent._consume_manual_intents()
    assert pos.target_px == 51_000.0
    assert _ack(ops)["status"] == "applied"

    _send(ops, {"intent_id": "i10", "action": "adjust_target", "target_px": "0"})
    agent._consume_manual_intents()
    assert pos.target_px == 0.0  # 0 = trail-only
    assert _ack(ops)["intent_id"] == "i10"


def test_intent_without_position_rejected() -> None:
    client, ops = _redis()
    agent = _agent(client)
    _setup(ops, agent, pos=None)
    _send(ops, {"intent_id": "i11", "action": "close"})

    agent._consume_manual_intents()

    ack = _ack(ops)
    assert ack["status"] == "rejected"
    assert ack["reason"] == "no_position"


def test_intent_with_missing_mark_rejected() -> None:
    client, ops = _redis()
    agent = _agent(client)
    _setup(ops, agent, _position(), mark=None)
    _send(ops, {"intent_id": "i12", "action": "close"})

    agent._consume_manual_intents()

    assert "BTC" in agent._open_positions
    ack = _ack(ops)
    assert ack["status"] == "rejected"
    assert ack["reason"] == "mark_unavailable"


def test_intent_consumed_exactly_once() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position()
    _setup(ops, agent, pos)
    _send(ops, {"intent_id": "i13", "action": "adjust_target", "target_px": "51000"})

    agent._consume_manual_intents()
    pos.target_px = 50_500.0  # simulate the engine moving on
    agent._consume_manual_intents()

    assert pos.target_px == 50_500.0  # not re-applied


def test_run_cycle_consumes_intents_while_kill_switch_active() -> None:
    """run_cycle: entry consumption is gated by the kill switch; intents are NOT."""
    from monitoring.metrics import MetricsEmitter
    from risk.hl_circuit_breakers import HLCircuitBreaker

    client, ops = _redis()
    agent = _agent(client)
    _setup(ops, agent, _position())
    ops.string_set("system:data_stale", "0")
    agent._kill_switch = HLKillSwitch(ops)
    agent._kill_switch.activate("test_halt")
    agent._circuit_breaker = HLCircuitBreaker(ops, agent._risk_config)
    agent._metrics = MetricsEmitter(ops)
    _send(ops, {"intent_id": "i14", "action": "close"})

    agent.run_cycle()

    assert "BTC" not in agent._open_positions
    assert _ack(ops)["status"] == "applied"
