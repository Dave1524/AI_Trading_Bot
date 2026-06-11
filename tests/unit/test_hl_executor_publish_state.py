"""Slice A read-path: the executor publishes the full managed per-position record.

``_publish_state`` previously wrote only ``{side, size, entry_px, stop_px}``. The
position-management terminal needs the rest of the managed state the executor holds
in process memory (target, R-unit, lifecycle, opened-at, peak, trade id, ATR,
MAE/MFE in R, regime-at-entry, time-stop) so the view builder can render the price
ladder / R-hero / engine-state chip without re-deriving the engine's decisions.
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
from redis_layer.keys import hl_executor_positions, regime_current
from redis_layer.operations import RedisOperations
from strategy.base import Signal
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


def _position(**overrides: object) -> _OpenPosition:
    base: dict[str, object] = dict(
        symbol="BTC", side=Side.LONG, size=0.5, entry_px=50_000.0,
        stop_loss_px=49_750.0, target_px=50_500.0, lifecycle=TradeLifecycle.TRAILING,
        filled_ts=1_700_000.0, atr_at_entry=100.0, r_distance=250.0,
        trade_id="hl_BTC_1", peak_mark_px=50_400.0,
    )
    base.update(overrides)
    pos = _OpenPosition(**base)  # type: ignore[arg-type]
    return pos


def _published(agent: HLExecutorAgent, ops: RedisOperations) -> dict:
    agent._publish_state()
    return json.loads(ops.string_get(hl_executor_positions()))["BTC"]


def test_publish_state_includes_managed_fields() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position()
    pos.regime_at_entry = "trending_up"
    agent._open_positions["BTC"] = pos
    payload = _published(agent, ops)

    # Original four — unchanged (raw enum value; the view builder lowercases).
    assert payload["side"] == "LONG"
    assert payload["size"] == 0.5
    assert payload["entry_px"] == 50_000.0
    assert payload["stop_px"] == 49_750.0
    # Managed fields — additive.
    assert payload["target_px"] == 50_500.0
    assert payload["r_distance"] == 250.0
    assert payload["lifecycle"] == "TRAILING"
    assert payload["opened_at_ms"] == 1_700_000_000  # filled_ts * 1000
    assert payload["peak_mark_px"] == 50_400.0
    assert payload["trade_id"] == "hl_BTC_1"
    assert payload["atr_at_entry"] == 100.0
    assert payload["regime_at_entry"] == "trending_up"
    assert "mae_r" in payload and "mfe_r" in payload
    assert "time_stop_sec" in payload


def test_publish_state_recomputes_mae_mfe_against_r_distance() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position()  # r_distance = 250, journal r_unit = entry*risk = 500
    agent._open_positions["BTC"] = pos
    agent._journal.open(pos.trade_id, "BTC", Side.LONG, pos.entry_px, 0, 10_000.0)
    agent._journal.sample(pos.trade_id, 49_900.0)  # -100 adverse
    agent._journal.sample(pos.trade_id, 50_200.0)  # +200 favorable
    payload = _published(agent, ops)

    # vs r_distance (250): -100/250 = -0.4, 200/250 = 0.8 — NOT the journal's
    # approximate r_unit (500) which would give -0.2 / 0.4.
    assert payload["mae_r"] == -0.4
    assert payload["mfe_r"] == 0.8


def test_publish_state_includes_raw_excursions_for_restart_seed() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position()
    agent._open_positions["BTC"] = pos
    agent._journal.open(pos.trade_id, "BTC", Side.LONG, pos.entry_px, 0, 10_000.0)
    agent._journal.sample(pos.trade_id, 49_900.0)  # -100 adverse
    agent._journal.sample(pos.trade_id, 50_200.0)  # +200 favorable
    payload = _published(agent, ops)

    # Raw price-delta excursions (not R) — the M0.3 rehydrate seeds the reopened
    # journal entry from these, so they must round-trip losslessly.
    assert payload["mae_px"] == -100.0
    assert payload["mfe_px"] == 200.0
    assert payload["sample_count"] == 2


def test_publish_state_failsafe_when_journal_entry_missing() -> None:
    client, ops = _redis()
    agent = _agent(client)
    agent._open_positions["BTC"] = _position(trade_id="no_journal_entry")
    payload = _published(agent, ops)
    assert payload["mae_r"] == 0.0
    assert payload["mfe_r"] == 0.0
    assert payload["mae_px"] == 0.0
    assert payload["mfe_px"] == 0.0
    assert payload["sample_count"] == 0


def test_publish_state_mae_mfe_fall_back_to_journal_R_when_no_r_distance() -> None:
    client, ops = _redis()
    agent = _agent(client)
    pos = _position(r_distance=0.0)  # stop-unavailable trade
    agent._open_positions["BTC"] = pos
    agent._journal.open(pos.trade_id, "BTC", Side.LONG, pos.entry_px, 0, 10_000.0)
    agent._journal.sample(pos.trade_id, 49_900.0)  # -100 → journal R = -100/500 = -0.2
    payload = _published(agent, ops)
    assert payload["mae_r"] == -0.2


def test_build_open_position_captures_regime_at_entry() -> None:
    client, ops = _redis()
    agent = _agent(client)
    ops.string_set(regime_current("BTC"), json.dumps({"regime": "volatile"}))
    signal = Signal(
        symbol="BTC", side=Side.LONG, size=0.01, confidence=0.65,
        setup_id="s1", exchange_ts=1000,
    )
    pos = agent._build_open_position("BTC", signal, 50_000.0, 0.01, None, {"atr_1m": 100.0})
    assert pos.regime_at_entry == "volatile"
