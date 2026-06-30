"""WI-1 — agent-level executor resume across a simulated restart.

The shared cursor/staleness primitives are unit-tested in
``test_hl_signal_durability`` and the risk hop is covered by ``HLSignalSource``
there. The adversarial review flagged the gap this file closes: the
``hl:risk_approved:{sym} -> Executor`` hop had no test that stands up a real
``HLExecutorAgent``, processes an approval up to id X, then recreates the agent
(restart) and proves the durable-resume + staleness behaviour END TO END.

Each test processes an entry X (durable cursor persisted to
``hl:stream_cursor:executor``), then a fresh agent on the same Redis must:
  * resume STRICTLY after X — re-processing X (an extra trade log) or skipping
    X+1 (off-by-one) both fail the test;
  * EXECUTE a fresh backlog approval that landed while down;
  * ACK-skip a STALE backlog approval — counted in
    ``signals_resumed_skipped_total``, NEVER ``record_reject`` (a replayed stale
    approval would otherwise feed consecutive_rejects -> kill switch).

Position rehydration is disabled so the restarted book is empty: this isolates
the stream-hop durability under test from the (separately covered) M0.3
position-rehydrate path, whose same-side dedup would otherwise mask a fresh
backlog fill.
"""

from __future__ import annotations

import json
import time

import pytest

from config.loader import load_config
from config.schema import RedisConfig
from pre_trade import build_context_from_signal
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_features,
    hl_monitoring_metrics,
    hl_risk_approved,
    hl_stream_cursor,
    hl_trade_log,
)
from redis_layer.operations import RedisOperations
from risk.hl_kill_switch import HLKillSwitch
from venues.hyperliquid.adapters import load_durable_cursor
from venues.hyperliquid.config import HLConfig

from agents.hl_executor_agent import HLExecutorAgent


def _redis() -> tuple[RedisClient, RedisOperations]:
    import fakeredis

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
        "max_position_pct": 0.05,
        "max_consecutive_rejects": 5,
        "risk_pct": 0.01,
        "k_atr": 2.0,
        # Empty book on restart: isolate the stream hop from M0.3 rehydrate.
        "rehydrate_positions": False,
    }


def _feat() -> dict:
    return {"updated_ts_ms": 1_000_000, "mark_px": 50_000.0, "oracle_px": 50_000.0, "atr_1m": 100.0}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _approved(setup: str, ts_ms: int, size: str = "0.01") -> dict[str, str]:
    ts = str(ts_ms)
    ctx = build_context_from_signal("BTC", setup, "LONG", 0.65, ts_ms, _feat())
    return {
        "symbol": "BTC",
        "side": "LONG",
        "size": size,
        "confidence": "0.65",
        "setup_id": setup,
        "exchange_ts": ts,
        "price": "50000",
        "pre_trade_score": "0.55",
        "pre_trade_context": ctx.to_json(),
    }


def _agent(client: RedisClient) -> HLExecutorAgent:
    return HLExecutorAgent(
        load_config(), _hl_config(), client, _risk_config(), capital_usd=10_000.0
    )


def _process_x(client: RedisClient, ops: RedisOperations, x_ts_ms: int) -> str:
    """Stand up the executor, process one approval X (fills), return its stream id."""
    agent = _agent(client)
    agent._initialize()
    ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
    x_id = ops.stream_add(hl_risk_approved("BTC"), _approved("x0", x_ts_ms))
    agent.run_cycle()
    agent._heartbeat.stop()
    assert _trade_log_setups(ops) == ["x0"], "X must fill exactly once"
    return x_id


def _trade_log_setups(ops: RedisOperations) -> list[str]:
    setups: list[str] = []
    for key in ops._r.keys("hl:trade_log:*"):
        tid = key.split(":")[-1]
        setups.append(ops.hash_get(hl_trade_log(tid)).get("setup_id"))
    return sorted(setups)


def _resumed_skipped(ops: RedisOperations) -> int:
    m = ops.hash_get(hl_monitoring_metrics()) or {}
    return int(m.get("signals_resumed_skipped_total", 0) or 0)


def _rejects_total(ops: RedisOperations) -> int:
    m = ops.hash_get(hl_monitoring_metrics()) or {}
    return int(m.get("rejects_total", 0) or 0)


# ---------------------------------------------------------------------------
# (1) Processing X persists the durable cursor under the registry helper key.
# ---------------------------------------------------------------------------


def test_processing_persists_durable_cursor():
    client, ops = _redis()
    x_id = _process_x(client, ops, _now_ms())

    assert load_durable_cursor(ops, "executor", "BTC") == x_id
    # Stored under the KEY_REGISTRY helper, field = symbol.
    assert ops.hash_get_field(hl_stream_cursor("executor"), "BTC") == x_id


# ---------------------------------------------------------------------------
# (b)+(c) Fresh backlog approval is executed; resume is strictly AFTER X.
# ---------------------------------------------------------------------------


def test_resume_executes_fresh_backlog_strictly_after_x():
    client, ops = _redis()
    now = _now_ms()
    x_id = _process_x(client, ops, now)

    # While "down", a FRESH approval (1s old) lands — it is the entry X+1.
    fresh_id = ops.stream_add(hl_risk_approved("BTC"), _approved("fresh", now - 1_000))

    agent = _agent(client)
    agent._initialize()  # loads durable cursor -> resume strictly after X
    agent.run_cycle()
    agent._heartbeat.stop()

    # X processed exactly once (not replayed), X+1 processed exactly once.
    assert _trade_log_setups(ops) == ["fresh", "x0"]
    assert _resumed_skipped(ops) == 0, "a fresh entry is not a skip"
    # Cursor advanced strictly past X+1 (off-by-one safe — X+1 not re-seen).
    assert load_durable_cursor(ops, "executor", "BTC") == fresh_id
    assert x_id != fresh_id


# ---------------------------------------------------------------------------
# (a) Stale backlog approval is ACK-skipped — counted, never a reject.
# ---------------------------------------------------------------------------


def test_resume_ack_skips_stale_backlog_without_reject():
    client, ops = _redis()
    now = _now_ms()
    _process_x(client, ops, now)
    assert _rejects_total(ops) == 0

    # While "down", a STALE approval (2 min old, past the 30s window) lands.
    stale_id = ops.stream_add(hl_risk_approved("BTC"), _approved("stale", now - 120_000))

    agent = _agent(client)
    agent._initialize()
    agent.run_cycle()
    agent._heartbeat.stop()

    # NOT executed: only X's trade log exists.
    assert _trade_log_setups(ops) == ["x0"]
    # Skip is observable.
    assert _resumed_skipped(ops) == 1
    # Crucially, an ACK-skip is NOT a reject: it must not feed consecutive_rejects
    # nor trip the kill switch (the whole point of the staleness filter).
    assert _rejects_total(ops) == 0
    assert HLKillSwitch(ops).is_active() is False
    assert agent._circuit_breaker._get_state().get("consecutive_rejects", "0") == "0"
    # Cursor advanced past the skipped entry — it is not re-seen next cycle.
    assert load_durable_cursor(ops, "executor", "BTC") == stale_id
    agent.run_cycle()
    assert _trade_log_setups(ops) == ["x0"]


if __name__ == "__main__":  # pragma: no cover - convenience only
    pytest.main([__file__, "-v"])
