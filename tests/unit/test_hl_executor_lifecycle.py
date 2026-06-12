"""Unit tests for the HL trade lifecycle state machine + executor enforcement.

SPEC-009 S1 (lifecycle), S8 (protective orders), S9 (failure-safe). The pure
``LifecycleManager`` / ``ActiveTrade`` tests live here alongside the executor
integration tests that drive stop placement, the failure-safe flatten, the
breakeven trail, and the stop-hit circuit breaker.
"""

from __future__ import annotations

import ast
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent, _OpenPosition
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from execution.lifecycle import ActiveTrade, LifecycleManager, TradeLifecycle
from pre_trade import build_context_from_signal
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_features,
    hl_kill_switch,
    hl_risk_approved,
    hl_trade_log,
    regime_current,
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


def _hl_config(symbols: list[str] | None = None) -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=symbols or ["BTC"],
    )


def _risk_config(**overrides: object) -> dict:
    base = {
        "daily_loss_cap_pct": 0.03,
        "session_drawdown_pause_pct": 0.02,
        "max_position_pct": 0.05,
        "max_total_exposure_pct": 0.20,
        "cooldown_sec": 300,
        "max_consecutive_rejects": 5,
        "max_slippage_breaches_in_window": 3,
        "slippage_window": 10,
        "max_ws_disconnects_in_window": 3,
        "ws_disconnect_window_sec": 60,
        "risk_pct": 0.01,
        "k_atr": 2.0,
        "stop_verify_timeout_sec": 5.0,
        "breakeven_at_r": 1.0,
        "max_consecutive_stop_hits": 5,
        "stop_hit_window_sec": 300,
    }
    base.update(overrides)
    return base


def _feat(mark: float = 50_000.0, atr: float = 100.0) -> dict:
    return {
        "updated_ts_ms": 1_000_000,
        "mark_px": mark,
        "oracle_px": mark,
        "atr_1m": atr,
    }


def _approved_payload(setup: str = "s1", ts: str = "1000", size: str = "0.01") -> dict[str, str]:
    """Approval with a REAL stop in the pre-trade context (stop_loss = 49_850)."""
    from exits.stop_engine import compute_stop_plan

    feat = _feat()
    plan = compute_stop_plan(
        entry_px=50_000.0, side="LONG", features=feat, regime_json=None,
        config={"k_atr_range": 1.5, "atr_key": "atr_1m"},
    )
    ctx = build_context_from_signal("BTC", setup, "LONG", 0.65, int(ts), feat, stop_plan=plan)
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


@pytest.fixture
def global_config():
    return load_config()


def _agent(client, **kwargs) -> HLExecutorAgent:
    return HLExecutorAgent(
        load_config(), _hl_config(), client, _risk_config(), capital_usd=10_000.0, **kwargs
    )


# --------------------------------------------------------------------------
# Pure state machine
# --------------------------------------------------------------------------


class TestLifecycleManager:
    def _trade(self, state: TradeLifecycle = TradeLifecycle.FILLED) -> ActiveTrade:
        return ActiveTrade(
            trade_id="t1", symbol="BTC", side=Side.LONG, size=0.01,
            entry_px=50_000.0, stop_loss_px=49_850.0, lifecycle=state,
        )

    def test_transition_advances_state(self):
        mgr = LifecycleManager()
        t = self._trade(TradeLifecycle.FILLED)
        mgr.transition(t, TradeLifecycle.STOP_VERIFIED)
        assert t.lifecycle == TradeLifecycle.STOP_VERIFIED

    def test_is_terminal_true_for_full_exit_and_post_trade(self):
        mgr = LifecycleManager()
        assert mgr.is_terminal(TradeLifecycle.FULL_EXIT) is True
        assert mgr.is_terminal(TradeLifecycle.POST_TRADE) is True

    def test_is_terminal_false_for_active(self):
        assert LifecycleManager().is_terminal(TradeLifecycle.ACTIVE) is False

    def test_terminal_state_is_sticky(self):
        mgr = LifecycleManager()
        t = self._trade(TradeLifecycle.FULL_EXIT)
        mgr.transition(t, TradeLifecycle.ACTIVE)
        assert t.lifecycle == TradeLifecycle.FULL_EXIT

    def test_terminal_can_advance_to_post_trade(self):
        mgr = LifecycleManager()
        t = self._trade(TradeLifecycle.FULL_EXIT)
        mgr.transition(t, TradeLifecycle.POST_TRADE)
        assert t.lifecycle == TradeLifecycle.POST_TRADE

    def test_active_trade_defaults(self):
        t = ActiveTrade(
            trade_id="t", symbol="BTC", side=Side.LONG, size=1.0,
            entry_px=100.0, stop_loss_px=95.0,
        )
        assert t.target_px == 0.0
        assert t.stop_order_id is None
        assert t.lifecycle == TradeLifecycle.FILLED
        assert t.r_distance == 0.0


# --------------------------------------------------------------------------
# Executor enforcement (stop placement, failure-safe flatten, breakeven, stop-hit)
# --------------------------------------------------------------------------


class TestExecutorStopPlacement:
    def test_happy_path_places_stop_and_reaches_active(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        assert pos.stop_loss_px > 0
        assert pos.stop_order_id is not None
        assert pos.lifecycle in (TradeLifecycle.ACTIVE, TradeLifecycle.STOP_VERIFIED)

    def test_journal_r_unit_is_actual_stop_distance(self, global_config):
        """2026-06-12 R-scale fix: the journal must divide by the placed stop
        distance (pos.r_distance), not the entry_px * risk_pct approximation,
        so a stop_hit journals at -1R."""
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        assert pos.r_distance == pytest.approx(abs(pos.entry_px - pos.stop_loss_px))
        entry = agent._journal.peek(pos.trade_id)
        assert entry is not None
        assert entry.r_unit == pytest.approx(pos.r_distance)
        assert entry.r_unit != pytest.approx(pos.entry_px * 0.01)

    def test_trade_log_carries_stop_fields(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="4000"), maxlen=1000)
        agent.run_cycle()
        tid = list(ops._r.keys("hl:trade_log:*"))[0].split(":")[-1]
        h = ops.hash_get(hl_trade_log(tid))
        for field in ("stop_loss_px", "stop_order_id", "lifecycle_state", "stop_verified_ts"):
            assert field in h, f"missing {field}"
        assert float(h["stop_loss_px"]) > 0


class TestFailureSafeFlatten:
    def test_stop_placement_failure_flattens_no_position_retained(self, global_config):
        client, ops = _redis()
        # Inject an exchange client whose protective-stop order is rejected.
        xclient = MagicMock()
        xclient.place_order.return_value = MagicMock(status="rejected", order_id="")
        agent = _agent(client, exchange_client=xclient)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="5000"), maxlen=1000)
        agent.run_cycle()
        # Failure-safe: the position was flattened, not retained naked.
        assert "BTC" not in agent._open_positions
        tid = list(ops._r.keys("hl:trade_log:*"))[0].split(":")[-1]
        h = ops.hash_get(hl_trade_log(tid))
        assert h.get("flatten_reason")

    def test_flatten_does_not_trip_circuit_breaker(self, global_config):
        client, ops = _redis()
        xclient = MagicMock()
        xclient.place_order.return_value = MagicMock(status="rejected", order_id="")
        agent = _agent(client, exchange_client=xclient)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="5500"), maxlen=1000)
        agent.run_cycle()
        # A protective flatten is not a reject — the kill switch must stay inactive.
        assert HLKillSwitch(ops).is_active() is False

    def test_post_fill_exception_flattens_no_naked_position(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="8000"), maxlen=1000)
        # An unexpected raise AFTER the position is recorded must flatten it (SPEC-009 S9).
        with patch.object(agent, "_protect_position", side_effect=RuntimeError("boom")):
            agent.run_cycle()
        assert "BTC" not in agent._open_positions


class TestBreakevenTrail:
    def test_breakeven_moves_stop_to_entry_at_1r(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="6000"), maxlen=1000)
        agent.run_cycle()  # opens LONG with stop at 49_850 (r_distance 150)
        pos = agent._open_positions["BTC"]
        entry = pos.entry_px
        # Mark advances +1R (150) -> breakeven should move the stop up to entry.
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=entry + pos.r_distance)), ttl=None)
        agent.run_cycle()
        moved = agent._open_positions["BTC"]
        assert moved.stop_loss_px >= entry
        assert moved.lifecycle == TradeLifecycle.TRAILING

    def test_trade_log_stop_loss_px_reflects_breakeven_move(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="6100"), maxlen=1000)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        tid = pos.trade_id
        entry_stop = float(ops.hash_get(hl_trade_log(tid))["stop_loss_px"])
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=pos.entry_px + pos.r_distance)), ttl=None)
        agent.run_cycle()
        moved = agent._open_positions["BTC"]
        # The trade log must show the live (moved) stop, not the stale entry-time stop.
        logged_stop = float(ops.hash_get(hl_trade_log(tid))["stop_loss_px"])
        assert logged_stop == pytest.approx(moved.stop_loss_px)
        assert logged_stop != entry_stop


class TestTrailingStop:
    """Bug 2: once TRAILING, the stop must Chandelier-ratchet off the favorable
    extreme — not sit parked at breakeven leaving open profit unprotected."""

    def _trailing_pos(
        self, side: Side, stop: float, peak: float, entry: float = 50_000.0
    ) -> _OpenPosition:
        return _OpenPosition(
            symbol="BTC", side=side, size=0.01, entry_px=entry,
            stop_loss_px=stop, lifecycle=TradeLifecycle.TRAILING,
            filled_ts=time.time(), atr_at_entry=100.0, r_distance=150.0,
            peak_mark_px=peak, trade_id="t_trail",
        )

    def _agent_with_pos(self, pos: _OpenPosition, feat: dict | None = None):
        # No _initialize(): the trail path needs only redis_ops + the config-derived
        # k_trail/atr_key set in __init__, and we skip the heartbeat thread.
        client, ops = _redis()
        agent = _agent(client)
        agent._open_positions["BTC"] = pos
        ops.string_set(hl_features("BTC"), json.dumps(feat or _feat()), ttl=None)
        return agent, ops

    def test_long_trail_ratchets_up(self):
        # peak 51_000, atr 100, k_trail 3 -> level 50_700 > stop 50_010 -> advance.
        pos = self._trailing_pos(Side.LONG, stop=50_010.0, peak=51_000.0)
        agent, _ = self._agent_with_pos(pos)
        agent._maybe_advance_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_700.0)

    def test_long_trail_never_decreases(self):
        # peak only 50_100 -> level 49_800 < stop 50_010 -> no widening.
        pos = self._trailing_pos(Side.LONG, stop=50_010.0, peak=50_100.0)
        agent, _ = self._agent_with_pos(pos)
        agent._maybe_advance_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_010.0)

    def test_short_trail_ratchets_down(self):
        # peak (lowest) 49_000, atr 100, k 3 -> level 49_300 < stop 49_990 -> advance.
        pos = self._trailing_pos(Side.SHORT, stop=49_990.0, peak=49_000.0)
        agent, _ = self._agent_with_pos(pos)
        agent._maybe_advance_trail(pos)
        assert pos.stop_loss_px == pytest.approx(49_300.0)

    def test_short_trail_never_increases(self):
        # peak 49_900 -> level 50_200 > stop 49_990 -> not more favorable -> no move.
        pos = self._trailing_pos(Side.SHORT, stop=49_990.0, peak=49_900.0)
        agent, _ = self._agent_with_pos(pos)
        agent._maybe_advance_trail(pos)
        assert pos.stop_loss_px == pytest.approx(49_990.0)

    def test_missing_atr_no_advance_no_crash(self):
        pos = self._trailing_pos(Side.LONG, stop=50_010.0, peak=51_000.0)
        # Features WITHOUT atr_1m -> failure-safe: stop untouched, no exception.
        agent, _ = self._agent_with_pos(pos, feat={"mark_px": 51_000.0, "oracle_px": 51_000.0})
        agent._maybe_advance_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_010.0)

    def test_trail_no_op_when_not_trailing(self):
        pos = self._trailing_pos(Side.LONG, stop=50_010.0, peak=51_000.0)
        pos.lifecycle = TradeLifecycle.ACTIVE
        agent, _ = self._agent_with_pos(pos)
        agent._maybe_advance_trail(pos)
        assert pos.stop_loss_px == pytest.approx(50_010.0)

    def test_breakeven_to_trail_handoff_advances_over_cycles(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="9500"), maxlen=1000)
        agent.run_cycle()  # open LONG: stop 49_850, r_distance 150
        entry = agent._open_positions["BTC"].entry_px
        r = agent._open_positions["BTC"].r_distance
        # +1R arms breakeven -> TRAILING (stop ~ entry + 0.1*atr); trail can't lift it yet.
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=entry + r)), ttl=None)
        agent.run_cycle()
        be_stop = agent._open_positions["BTC"].stop_loss_px
        assert agent._open_positions["BTC"].lifecycle == TradeLifecycle.TRAILING
        # Price runs to entry+1000 -> Chandelier lifts stop to peak - k_trail*atr = entry+700.
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=entry + 1000.0)), ttl=None)
        agent.run_cycle()
        trailed = agent._open_positions["BTC"].stop_loss_px
        assert trailed > be_stop
        assert trailed == pytest.approx(entry + 700.0)
        # Pull back above the trailed stop -> ratchet holds (no widening).
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=entry + 800.0)), ttl=None)
        agent.run_cycle()
        assert agent._open_positions["BTC"].stop_loss_px == pytest.approx(entry + 700.0)


class TestStopHitExit:
    def test_stop_hit_closes_position_and_records(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="7000"), maxlen=1000)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        # Mark drops below the stop -> stop-hit exit closes the position.
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=pos.stop_loss_px - 10)), ttl=None)
        agent.run_cycle()
        assert "BTC" not in agent._open_positions


class TestStopExitAttribution:
    """A protective-stop loss and a breakeven-stop flat-exit must NOT share the
    same ``exit_reason``: the first is a real loss, the second is a profit-protective
    exit that happens to reuse the stop-fill path. Conflating them mislabels winners
    as stop-outs and (worse) lets a run of breakeven exits trip the loss breaker."""

    def _open_long(self, ops, agent, ts: str):
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts=ts), maxlen=1000)
        agent.run_cycle()
        return agent._open_positions["BTC"]

    def _move_to_breakeven(self, ops, agent, pos):
        """Advance the mark +1R so the breakeven stop arms (lifecycle -> TRAILING)."""
        ops.string_set(
            hl_features("BTC"),
            json.dumps(_feat(mark=pos.entry_px + pos.r_distance)),
            ttl=None,
        )
        agent.run_cycle()
        moved = agent._open_positions["BTC"]
        assert moved.lifecycle == TradeLifecycle.TRAILING
        return moved

    def test_protective_stop_hit_labeled_stop_hit(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        pos = self._open_long(ops, agent, ts="7100")
        tid = pos.trade_id
        # Hit the original protective stop while still ACTIVE (a real loss).
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=pos.stop_loss_px - 10)), ttl=None)
        agent.run_cycle()
        assert ops.hash_get(hl_trade_log(tid))["exit_reason"] == "stop_hit"

    def test_breakeven_stop_hit_labeled_breakeven_stop(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        pos = self._open_long(ops, agent, ts="7200")
        tid = pos.trade_id
        moved = self._move_to_breakeven(ops, agent, pos)
        # Tick back through the moved (breakeven) stop while still in profit.
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=moved.stop_loss_px - 5)), ttl=None)
        agent.run_cycle()
        assert "BTC" not in agent._open_positions
        assert ops.hash_get(hl_trade_log(tid))["exit_reason"] == "breakeven_stop"

    def test_protective_stop_hit_can_trip_kill_switch(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            load_config(), _hl_config(), client,
            _risk_config(max_consecutive_stop_hits=1), capital_usd=10_000.0,
        )
        agent._initialize()
        pos = self._open_long(ops, agent, ts="7300")
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=pos.stop_loss_px - 10)), ttl=None)
        agent.run_cycle()
        assert HLKillSwitch(ops).is_active() is True

    def test_breakeven_stop_hit_does_not_trip_kill_switch(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            load_config(), _hl_config(), client,
            _risk_config(max_consecutive_stop_hits=1), capital_usd=10_000.0,
        )
        agent._initialize()
        pos = self._open_long(ops, agent, ts="7400")
        moved = self._move_to_breakeven(ops, agent, pos)
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=moved.stop_loss_px - 5)), ttl=None)
        agent.run_cycle()
        assert "BTC" not in agent._open_positions
        # A breakeven exit is not a loss — it must never feed the stop-hit breaker.
        assert HLKillSwitch(ops).is_active() is False


class TestExitFacts:
    """Slice B (decision vocabulary): on close the trade-log hash must additionally
    carry ``exit_ts`` (ms int), ``exit_px``, and ``realized_r`` (gross, from the real
    stop distance). They are written at close because the hash's ``stop_loss_px`` is
    the live (possibly trailed) stop, so realized R is not reconstructable later."""

    def _open_long(self, ops, agent, ts: str) -> _OpenPosition:
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts=ts), maxlen=1000)
        agent.run_cycle()
        return agent._open_positions["BTC"]

    def test_protective_stop_hit_writes_minus_one_r(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        pos = self._open_long(ops, agent, ts="7600")
        tid, stop = pos.trade_id, pos.stop_loss_px
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=stop - 10)), ttl=None)
        agent.run_cycle()
        h = ops.hash_get(hl_trade_log(tid))
        assert h["exit_reason"] == "stop_hit"
        assert int(h["exit_ts"]) > 0
        # Exit fills at the stop price (not the mark) — see _manage_active_trades.
        assert float(h["exit_px"]) == pytest.approx(stop)
        # Protective stop sits exactly 1R below entry -> realized -1.0R.
        assert float(h["realized_r"]) == pytest.approx(-1.0, abs=1e-3)

    def test_breakeven_stop_writes_positive_realized_r(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        pos = self._open_long(ops, agent, ts="7700")
        tid, entry, r_dist = pos.trade_id, pos.entry_px, pos.r_distance
        # +1R arms breakeven (stop -> entry + 0.1*ATR, lifecycle TRAILING).
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=entry + r_dist)), ttl=None)
        agent.run_cycle()
        moved = agent._open_positions["BTC"]
        be_stop = moved.stop_loss_px
        assert be_stop > entry
        # Tick back through the breakeven stop while still in profit.
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=be_stop - 5)), ttl=None)
        agent.run_cycle()
        h = ops.hash_get(hl_trade_log(tid))
        assert h["exit_reason"] == "breakeven_stop"
        assert float(h["exit_px"]) == pytest.approx(be_stop)
        assert float(h["realized_r"]) == pytest.approx((be_stop - entry) / r_dist, abs=1e-3)
        assert float(h["realized_r"]) > 0

    def test_reversal_close_writes_exit_facts(self):
        client, ops = _redis()
        agent = _agent(client)
        pos = _OpenPosition(
            symbol="BTC", side=Side.LONG, size=0.01, entry_px=50_000.0,
            stop_loss_px=49_850.0, r_distance=150.0, trade_id="t_rev",
        )
        agent._open_positions["BTC"] = pos
        agent._close_existing_for_reversal("BTC", 50_300.0)
        h = ops.hash_get(hl_trade_log("t_rev"))
        assert h["exit_reason"] == "reversal_signal"
        assert int(h["exit_ts"]) > 0
        assert float(h["exit_px"]) == pytest.approx(50_300.0)
        assert float(h["realized_r"]) == pytest.approx((50_300.0 - 50_000.0) / 150.0, abs=1e-3)

    def test_realized_r_is_zero_when_r_distance_unknown(self):
        client, ops = _redis()
        agent = _agent(client)
        pos = _OpenPosition(
            symbol="BTC", side=Side.LONG, size=0.01, entry_px=50_000.0,
            stop_loss_px=0.0, r_distance=0.0, trade_id="t_zero",
        )
        agent._open_positions["BTC"] = pos
        agent._close_position("BTC", 50_100.0, "flatten", "manual")
        h = ops.hash_get(hl_trade_log("t_zero"))
        assert h["realized_r"] == "0"
        assert float(h["exit_px"]) == pytest.approx(50_100.0)


class TestTakeProfit:
    """Follow-up: with targets populated (risk agent wires compute_target_plan), the
    executor places a TP trigger and exits on a target hit."""

    def _approved_with_target(self, ts: str = "9000") -> dict[str, str]:
        from exits.stop_engine import compute_stop_plan
        from exits.target_planner import compute_target_plan

        feat = _feat()
        plan = compute_stop_plan(
            entry_px=50_000.0, side="LONG", features=feat, regime_json=None,
            config={"k_atr_range": 1.5, "atr_key": "atr_1m"},
        )
        tplan = compute_target_plan(
            stop_plan=plan, entry_px=50_000.0, side="LONG", features=feat,
            config={"min_r_range": 2.0, "min_net_r": 0.5},
        )
        ctx = build_context_from_signal(
            "BTC", "s1", "LONG", 0.65, int(ts), feat, stop_plan=plan, target_plan=tplan,
        )
        return {
            "symbol": "BTC", "side": "LONG", "size": "0.01", "confidence": "0.65",
            "setup_id": "s1", "exchange_ts": ts, "price": "50000",
            "pre_trade_score": "0.6", "pre_trade_context": ctx.to_json(),
        }

    def test_tp_order_placed_when_target_present(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), self._approved_with_target("9000"), maxlen=1000)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        assert pos.target_px > 50_000.0
        assert pos.tp_order_id is not None

    def test_target_hit_closes_position(self, global_config):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), self._approved_with_target("9100"), maxlen=1000)
        agent.run_cycle()
        target = agent._open_positions["BTC"].target_px
        # Mark rises through the take-profit -> TP exit closes the position.
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=target + 10)), ttl=None)
        agent.run_cycle()
        assert "BTC" not in agent._open_positions


def test_track_boundary_no_contracts_in_lifecycle():
    root = Path(__file__).resolve().parents[2] / "src" / "execution" / "lifecycle.py"
    tree = ast.parse(root.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] == "contracts":
                pytest.fail("lifecycle imports contracts")
