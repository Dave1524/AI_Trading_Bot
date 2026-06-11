"""M0.1 — multi-tranche scale-out exits: planner ladder, contract round-trip,
executor per-tranche fills (paper mode).

Replaces the single all-or-nothing TP (``targets[0]``) with an ordered ladder of
priced rungs + per-tranche fractions of the INITIAL size. Stop checks still run
first each cycle on the whole remaining size; the stop-ratchet behavior itself is
M0.3 (here the legacy breakeven/Chandelier management keeps running unchanged).

Round numbers used throughout: entry 50_000, ATR 100, k_atr_range 1.5 → stop
49_850 (1R = 150); zero-cost planner config + min_r_range 2.0 → d₁ = 300 →
TP1 = 50_300, TP2 = 50_600, TP3 = 50_900, …
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from exits.stop_engine import compute_stop_plan
from exits.target_planner import compute_target_plan
from exits.tp_split_policy import TP_SPLIT_PRESETS, TPSplitPolicy
from pre_trade import build_context_from_signal
from pre_trade.context import PreTradeContext
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_risk_approved, hl_trade_log
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig

ENTRY = 50_000.0
ATR = 100.0
STOP = 49_850.0   # k_atr_range 1.5 × ATR 100
R_DIST = 150.0
TP1 = 50_300.0    # entry + 2.0R (min_r_range) with zero costs
TP2 = 50_600.0
SIZE = 0.01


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


def _feat(mark: float = ENTRY, atr: float = ATR) -> dict:
    return {
        "updated_ts_ms": 1_000_000,
        "mark_px": mark,
        "oracle_px": mark,
        "atr_1m": atr,
    }


_ZERO_COST_CFG = {
    "min_r": 1.5,
    "min_r_range": 2.0,
    "min_net_r": 0.5,
    "entry_slippage_bps": 0.0,
    "exit_slippage_bps": 0.0,
    "taker_fee_entry_bps": 0.0,
    "taker_fee_exit_bps": 0.0,
}


def _ladder_plan(tp_split: TPSplitPolicy | None, side: str = "LONG"):
    feat = _feat()
    stop_plan = compute_stop_plan(
        entry_px=ENTRY, side=side, features=feat, regime_json=None,
        config={"k_atr_range": 1.5, "atr_key": "atr_1m"},
    )
    return stop_plan, compute_target_plan(
        stop_plan, ENTRY, side, feat, _ZERO_COST_CFG, tp_split=tp_split
    )


def _approved_payload(tp_split: TPSplitPolicy | None, ts: str = "1000") -> dict[str, str]:
    stop_plan, target_plan = _ladder_plan(tp_split)
    ctx = build_context_from_signal(
        "BTC", "tranche_test", "LONG", 0.65, int(ts), _feat(),
        stop_plan=stop_plan, target_plan=target_plan,
    )
    return {
        "symbol": "BTC",
        "side": "LONG",
        "size": str(SIZE),
        "confidence": "0.65",
        "setup_id": "tranche_test",
        "exchange_ts": ts,
        "price": str(ENTRY),
        "pre_trade_score": "0.55",
        "pre_trade_context": ctx.to_json(),
    }


def _agent(client) -> HLExecutorAgent:
    return HLExecutorAgent(
        load_config(), _hl_config(), client, _risk_config(), capital_usd=10_000.0
    )


def _open_long(ops, agent, tp_split: TPSplitPolicy | None, ts: str = "1000"):
    ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
    ops.stream_add(hl_risk_approved("BTC"), _approved_payload(tp_split, ts=ts), maxlen=1000)
    agent.run_cycle()
    return agent._open_positions["BTC"]


def _cycle_at(ops, agent, mark: float) -> None:
    ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=mark)), ttl=None)
    agent.run_cycle()


# --------------------------------------------------------------------------
# Target planner: TP ladder from a TPSplitPolicy


class TestPlannerLadder:
    def test_long_40_40_20_ladder(self):
        _, plan = _ladder_plan(TP_SPLIT_PRESETS["40_40_20"])
        assert plan is not None
        assert plan.targets_px == pytest.approx((TP1, TP2))
        assert plan.tranche_fractions == pytest.approx((0.40, 0.40))
        assert plan.net_target_1_px == pytest.approx(plan.targets_px[0])

    def test_short_ladder_mirrors_down(self):
        _, plan = _ladder_plan(TP_SPLIT_PRESETS["40_40_20"], side="SHORT")
        assert plan is not None
        assert plan.targets_px == pytest.approx((49_700.0, 49_400.0))

    def test_5x20_has_four_priced_rungs(self):
        _, plan = _ladder_plan(TP_SPLIT_PRESETS["5x20"])
        assert plan is not None
        assert plan.targets_px == pytest.approx((50_300.0, 50_600.0, 50_900.0, 51_200.0))
        assert plan.tranche_fractions == pytest.approx((0.20,) * 4)

    def test_no_split_keeps_legacy_plan_empty_ladder(self):
        _, plan = _ladder_plan(None)
        assert plan is not None
        assert plan.targets_px == ()
        assert plan.tranche_fractions == ()


# --------------------------------------------------------------------------
# Contract: ExitPlaybook tranche_mode survives the wire


class TestExitPlaybookTrancheMode:
    def test_ladder_plan_sets_tranche_mode_and_round_trips(self):
        stop_plan, plan = _ladder_plan(TP_SPLIT_PRESETS["40_40_20"])
        ctx = build_context_from_signal(
            "BTC", "s", "LONG", 0.65, 1000, _feat(), stop_plan=stop_plan, target_plan=plan
        )
        assert ctx.exit_rules.tranche_mode is True
        assert ctx.exit_rules.targets == pytest.approx([TP1, TP2])
        assert ctx.exit_rules.partials == pytest.approx([0.40, 0.40])

        parsed = PreTradeContext.from_json(ctx.to_json())
        assert parsed.exit_rules.tranche_mode is True
        assert parsed.exit_rules.targets == pytest.approx([TP1, TP2])
        assert parsed.exit_rules.partials == pytest.approx([0.40, 0.40])

    def test_legacy_plan_keeps_tranche_mode_false(self):
        stop_plan, plan = _ladder_plan(None)
        ctx = build_context_from_signal(
            "BTC", "s", "LONG", 0.65, 1000, _feat(), stop_plan=stop_plan, target_plan=plan
        )
        assert ctx.exit_rules.tranche_mode is False
        assert ctx.exit_rules.targets == pytest.approx([plan.net_target_1_px])
        parsed = PreTradeContext.from_json(ctx.to_json())
        assert parsed.exit_rules.tranche_mode is False


# --------------------------------------------------------------------------
# Executor: per-tranche fills in paper mode


class TestScaleOut:
    def setup_method(self):
        self.client, self.ops = _redis()
        self.agent = _agent(self.client)
        self.agent._initialize()

    def test_tp1_scales_out_first_tranche(self):
        pos = _open_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        assert pos.initial_size == pytest.approx(SIZE)
        assert pos.tp_targets_px == pytest.approx([TP1, TP2])
        assert pos.target_px == pytest.approx(TP1)

        _cycle_at(self.ops, self.agent, TP1)

        pos = self.agent._open_positions["BTC"]
        assert pos.tranches_filled == 1
        assert pos.size == pytest.approx(0.006)
        assert pos.target_px == pytest.approx(TP2)
        assert self.agent._realized_pnl_usd == pytest.approx(0.004 * 300.0)
        log = self.ops.hash_get(hl_trade_log(pos.trade_id))
        assert log["partial_exit_reason"] == "tp1_fill"
        assert float(log["partial_exit_px"]) == pytest.approx(TP1)
        assert log["tranches_filled"] == "1"
        assert float(log["remaining_size"]) == pytest.approx(0.006)

    def test_tp2_scales_out_second_tranche_runner_remains(self):
        _open_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(self.ops, self.agent, TP1)
        _cycle_at(self.ops, self.agent, TP2)

        pos = self.agent._open_positions["BTC"]
        assert pos.tranches_filled == 2
        assert pos.size == pytest.approx(0.002)
        assert pos.target_px == 0.0  # ladder exhausted; runner has no priced TP
        assert self.agent._realized_pnl_usd == pytest.approx(0.004 * 300.0 + 0.004 * 600.0)

    def test_gap_through_fills_each_rung_at_its_price(self):
        _open_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(self.ops, self.agent, 50_700.0)  # gaps through TP1 AND TP2

        pos = self.agent._open_positions["BTC"]
        assert pos.tranches_filled == 2
        assert pos.size == pytest.approx(0.002)
        # Each tranche filled at its own rung price, not at the gap mark.
        assert self.agent._realized_pnl_usd == pytest.approx(0.004 * 300.0 + 0.004 * 600.0)

    def test_no_runner_policy_closes_full_at_last_rung_blended(self):
        fifty_fifty = TPSplitPolicy(name="50_50", splits=(0.5, 0.5), runner_last=False)
        pos = _open_long(self.ops, self.agent, fifty_fifty)
        trade_id = pos.trade_id

        _cycle_at(self.ops, self.agent, TP1)
        assert self.agent._open_positions["BTC"].size == pytest.approx(0.005)
        _cycle_at(self.ops, self.agent, TP2)

        assert "BTC" not in self.agent._open_positions
        assert self.agent._realized_pnl_usd == pytest.approx(0.005 * 300.0 + 0.005 * 600.0)
        log = self.ops.hash_get(hl_trade_log(trade_id))
        assert log["exit_reason"] == "target_hit"
        assert float(log["exit_vwap_px"]) == pytest.approx(50_450.0)
        assert float(log["realized_r"]) == pytest.approx(3.0)

    def test_tranche_then_stop_closes_remainder_blended(self):
        pos = _open_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        trade_id = pos.trade_id

        _cycle_at(self.ops, self.agent, TP1)   # tranche 1 fills; legacy BE arms (trail style)
        be_stop = self.agent._open_positions["BTC"].stop_loss_px
        assert be_stop == pytest.approx(ENTRY + 0.1 * ATR)  # legacy breakeven unchanged in M0.1

        _cycle_at(self.ops, self.agent, be_stop - 110.0)    # cross the BE stop

        assert "BTC" not in self.agent._open_positions
        log = self.ops.hash_get(hl_trade_log(trade_id))
        assert log["exit_reason"] == "breakeven_stop"
        vwap = (0.004 * TP1 + 0.006 * be_stop) / SIZE
        assert float(log["exit_vwap_px"]) == pytest.approx(vwap)
        assert float(log["realized_r"]) == pytest.approx((vwap - ENTRY) / R_DIST, abs=1e-3)

    def test_legacy_context_full_close_unchanged(self):
        pos = _open_long(self.ops, self.agent, None)
        trade_id = pos.trade_id
        assert pos.tp_targets_px == []
        assert pos.target_px == pytest.approx(TP1)  # single net target

        _cycle_at(self.ops, self.agent, TP1)

        assert "BTC" not in self.agent._open_positions
        log = self.ops.hash_get(hl_trade_log(trade_id))
        assert log["exit_reason"] == "target_hit"
        assert float(log["exit_vwap_px"]) == pytest.approx(TP1)

    def test_manual_partial_close_composes_with_ladder(self):
        _open_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        assert self.agent.partial_close("BTC", 0.5)  # manual: 0.01 -> 0.005
        _cycle_at(self.ops, self.agent, TP1)

        pos = self.agent._open_positions["BTC"]
        # Tranche is 40% of INITIAL (0.004), clamped to remaining: 0.005 - 0.004.
        assert pos.size == pytest.approx(0.001)
        assert pos.tranches_filled == 1

    def test_payload_publishes_tranche_state(self):
        _open_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(self.ops, self.agent, TP1)

        pos = self.agent._open_positions["BTC"]
        payload = self.agent._position_payload(pos)
        assert payload["initial_size"] == pytest.approx(SIZE)
        assert payload["tp_targets_px"] == pytest.approx([TP1, TP2])
        assert payload["tp_fractions"] == pytest.approx([0.40, 0.40])
        assert payload["tranches_filled"] == 1
        assert payload["runner_fraction"] == pytest.approx(0.20)
        assert payload["setup_id"] == "tranche_test"


class TestSideAccounting:
    def test_short_tranches_realize_positive_pnl_on_drop(self):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()

        feat = _feat()
        stop_plan = compute_stop_plan(
            entry_px=ENTRY, side="SHORT", features=feat, regime_json=None,
            config={"k_atr_range": 1.5, "atr_key": "atr_1m"},
        )
        plan = compute_target_plan(
            stop_plan, ENTRY, "SHORT", feat, _ZERO_COST_CFG,
            tp_split=TP_SPLIT_PRESETS["40_40_20"],
        )
        ctx = build_context_from_signal(
            "BTC", "s", "SHORT", 0.65, 1000, feat, stop_plan=stop_plan, target_plan=plan
        )
        payload = {
            "symbol": "BTC", "side": "SHORT", "size": str(SIZE), "confidence": "0.65",
            "setup_id": "s", "exchange_ts": "1000", "price": str(ENTRY),
            "pre_trade_score": "0.55", "pre_trade_context": ctx.to_json(),
        }
        ops.string_set(hl_features("BTC"), json.dumps(feat), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), payload, maxlen=1000)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        assert pos.side == Side.SHORT
        assert pos.tp_targets_px == pytest.approx([49_700.0, 49_400.0])

        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=49_700.0)), ttl=None)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        assert pos.tranches_filled == 1
        assert agent._realized_pnl_usd == pytest.approx(0.004 * 300.0)
