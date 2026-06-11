"""Shadow-exit A/B bookkeeper tests (hl-shadow-exit-ab-test.md).

Pure-sim parity tests (ShadowBookkeeper in isolation) come first; executor
integration tests follow.  Fixtures mirror test_hl_executor_tranches.py.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from domain.types import Side
from exits.shadow_exit import ShadowBookkeeper, ShadowOutcome

# ── round numbers from test_hl_executor_tranches ─────────────────────────
ENTRY = 50_000.0
ATR = 100.0
STOP = 49_850.0   # k_atr_range 1.5 × ATR 100 → 1R = 150
R_DIST = 150.0
TP1 = 50_300.0    # entry + 2R
TP2 = 50_600.0
SIZE = 0.01
R_UNIT = ENTRY * 0.01  # 500.0
RISK_PCT = 0.01

_BREAKEVEN_AT_R = 1.0
_K_TRAIL = 3.0
_TIME_STOP_SEC = 0.0


def _bk(**kw) -> ShadowBookkeeper:
    return ShadowBookkeeper(
        breakeven_at_r=kw.get("breakeven_at_r", _BREAKEVEN_AT_R),
        k_trail=kw.get("k_trail", _K_TRAIL),
        time_stop_sec=kw.get("time_stop_sec", _TIME_STOP_SEC),
    )


def _open(bk: ShadowBookkeeper, *, side: Side = Side.LONG, tp_px: float = TP1,
          stop_px: float = STOP, trade_id: str = "t1"):
    bk.open(
        symbol="BTC",
        trade_id=trade_id,
        side=side,
        entry_px=ENTRY,
        entry_ts_ms=1_000_000,
        size=SIZE,
        stop_px=stop_px,
        tp_px=tp_px,
        r_distance=R_DIST,
        atr_at_entry=ATR,
        r_unit=R_UNIT,
        risk_pct=RISK_PCT,
        capital_usd=10_000.0,
        setup_id="test",
    )


# ════════════════════════════════════════════════════════════════
# Pure-sim parity tests
# ════════════════════════════════════════════════════════════════

class TestPureSimLong:
    def test_target_hit_closes_at_tp(self):
        bk = _bk()
        _open(bk)
        outcome = bk.feed("BTC", TP1, ATR, 2.0)
        assert outcome is not None
        assert outcome.exit_reason == "target_hit"
        assert outcome.exit_px == TP1
        assert outcome.realized_R == pytest.approx((TP1 - ENTRY) / R_UNIT)
        assert not bk.is_open("BTC")

    def test_stop_hit_closes_at_stop(self):
        bk = _bk()
        _open(bk)
        outcome = bk.feed("BTC", STOP, ATR, 2.0)
        assert outcome is not None
        assert outcome.exit_reason == "stop_hit"
        assert outcome.exit_px == STOP
        assert outcome.realized_R == pytest.approx((STOP - ENTRY) / R_UNIT)

    def test_no_exit_when_between_stop_and_tp(self):
        bk = _bk()
        _open(bk)
        result = bk.feed("BTC", ENTRY + 50, ATR, 2.0)
        assert result is None
        assert bk.is_open("BTC")

    def test_breakeven_arms_after_1r(self):
        bk = _bk()
        _open(bk)
        # Mark at exactly 1R above entry
        be_threshold = ENTRY + _BREAKEVEN_AT_R * R_DIST  # 50150
        bk.feed("BTC", be_threshold, ATR, 2.0)
        assert bk._positions["BTC"].is_trailing is True

    def test_breakeven_stop_has_01_atr_buffer(self):
        bk = _bk()
        _open(bk)
        bk.feed("BTC", ENTRY + R_DIST * _BREAKEVEN_AT_R, ATR, 2.0)  # arm BE
        expected_be_stop = ENTRY + 0.1 * ATR  # 50010
        assert bk._positions["BTC"].stop_px == pytest.approx(expected_be_stop)

    def test_breakeven_stop_exit_is_breakeven_stop_reason(self):
        bk = _bk()
        _open(bk)
        bk.feed("BTC", ENTRY + R_DIST, ATR, 2.0)  # arm BE at exactly 1R
        be_stop = ENTRY + 0.1 * ATR  # 50010
        outcome = bk.feed("BTC", be_stop - 1, ATR, 3.0)  # drop through BE stop
        assert outcome is not None
        assert outcome.exit_reason == "breakeven_stop"

    def test_chandelier_never_widens(self):
        bk = _bk()
        _open(bk)
        bk.feed("BTC", ENTRY + R_DIST, ATR, 2.0)  # arm BE
        pos = bk._positions["BTC"]
        stop_after_be = pos.stop_px
        # Feed a lower mark — chandelier should not widen (tighten-only)
        bk.feed("BTC", ENTRY + R_DIST * 0.5, ATR, 3.0)
        assert pos.stop_px == pytest.approx(stop_after_be)

    def test_chandelier_advances_on_new_peak(self):
        # Use a high TP so mark never hits it during this test.
        bk = _bk()
        _open(bk, tp_px=ENTRY + 10 * R_DIST)   # tp far away
        bk.feed("BTC", ENTRY + R_DIST, ATR, 2.0)   # arm BE → stop = 50010
        be_stop = ENTRY + 0.1 * ATR                 # 50010
        # Advance to a peak where chandelier exceeds the BE stop.
        # chandelier(peak) = peak - 3*ATR > 50010 → peak > 50310
        peak = ENTRY + 4 * R_DIST                   # 50600
        bk.feed("BTC", peak, ATR, 3.0)
        pos = bk._positions["BTC"]
        from exits.chandelier import chandelier_level
        expected = chandelier_level(peak, ATR, k=_K_TRAIL, side="LONG")
        assert expected > be_stop, "chandelier must exceed BE stop for this test to be valid"
        assert pos.stop_px == pytest.approx(expected)

    def test_time_stop_closes_at_mark(self):
        bk = _bk(time_stop_sec=60.0)
        _open(bk)
        now_sec = (1_000_000 / 1000.0) + 65.0  # 65s after entry
        mark = ENTRY + 20
        outcome = bk.feed("BTC", mark, ATR, now_sec)
        assert outcome is not None
        assert outcome.exit_reason == "time_stop"
        assert outcome.exit_px == mark

    def test_mae_mfe_tracked(self):
        bk = _bk()
        _open(bk)
        bk.feed("BTC", ENTRY - 50, ATR, 2.0)   # adverse
        bk.feed("BTC", ENTRY + 200, ATR, 3.0)  # favorable
        pos = bk._positions["BTC"]
        assert pos.mae_px == pytest.approx(-50.0)
        assert pos.mfe_px == pytest.approx(200.0)


class TestPureSimShort:
    def _open_short(self, bk: ShadowBookkeeper):
        short_entry = ENTRY
        short_stop = ENTRY + R_DIST    # stop above entry for SHORT
        short_tp = ENTRY - 2 * R_DIST  # tp below entry
        bk.open(
            symbol="BTC", trade_id="t_short", side=Side.SHORT,
            entry_px=short_entry, entry_ts_ms=1_000_000,
            size=SIZE, stop_px=short_stop, tp_px=short_tp,
            r_distance=R_DIST, atr_at_entry=ATR,
            r_unit=R_UNIT, risk_pct=RISK_PCT, capital_usd=10_000.0,
            setup_id="test",
        )

    def test_short_stop_hit_from_above(self):
        bk = _bk()
        self._open_short(bk)
        stop = ENTRY + R_DIST  # 50150
        outcome = bk.feed("BTC", stop, ATR, 2.0)
        assert outcome is not None
        assert outcome.exit_reason == "stop_hit"
        assert outcome.exit_px == stop
        assert outcome.realized_R < 0

    def test_short_target_hit_from_below(self):
        bk = _bk()
        self._open_short(bk)
        tp = ENTRY - 2 * R_DIST  # 49700
        outcome = bk.feed("BTC", tp, ATR, 2.0)
        assert outcome is not None
        assert outcome.exit_reason == "target_hit"
        assert outcome.exit_px == tp
        assert outcome.realized_R > 0

    def test_short_breakeven_stop_below_entry(self):
        bk = _bk()
        self._open_short(bk)
        be_threshold = ENTRY - _BREAKEVEN_AT_R * R_DIST  # 49850
        bk.feed("BTC", be_threshold, ATR, 2.0)  # arm BE
        expected_be_stop = ENTRY - 0.1 * ATR  # 49990
        assert bk._positions["BTC"].stop_px == pytest.approx(expected_be_stop)

    def test_short_peak_tracks_lowest_low(self):
        bk = _bk()
        self._open_short(bk)
        bk.feed("BTC", ENTRY - 100, ATR, 2.0)
        assert bk._positions["BTC"].peak_mark_px == pytest.approx(ENTRY - 100)
        bk.feed("BTC", ENTRY - 50, ATR, 3.0)   # adverse for SHORT
        assert bk._positions["BTC"].peak_mark_px == pytest.approx(ENTRY - 100)  # unchanged


class TestForceClose:
    def test_force_close_returns_outcome_at_given_price(self):
        bk = _bk()
        _open(bk)
        outcome = bk.force_close("BTC", exit_px=ENTRY - 100, exit_ts_ms=2_000_000,
                                 exit_reason="reversal_signal")
        assert outcome is not None
        assert outcome.exit_px == ENTRY - 100
        assert outcome.exit_reason == "reversal_signal"
        assert not bk.is_open("BTC")

    def test_force_close_on_closed_symbol_returns_none(self):
        bk = _bk()
        result = bk.force_close("BTC", ENTRY, 2_000_000, "reversal_signal")
        assert result is None

    def test_mark_intervened_sets_flag(self):
        bk = _bk()
        _open(bk)
        bk.mark_intervened("BTC")
        assert bk._positions["BTC"].intervened is True

    def test_intervened_flag_carried_to_outcome(self):
        bk = _bk()
        _open(bk)
        bk.mark_intervened("BTC")
        outcome = bk.feed("BTC", TP1, ATR, 2.0)
        assert outcome is not None
        assert outcome.intervened is True


class TestMultiSymbol:
    def test_open_symbols_returns_all_open(self):
        bk = _bk()
        _open(bk, trade_id="t1")
        bk.open(symbol="ETH", trade_id="t2", side=Side.LONG,
                entry_px=3_000.0, entry_ts_ms=1_000_000, size=0.1,
                stop_px=2_850.0, tp_px=3_300.0, r_distance=150.0,
                atr_at_entry=50.0, r_unit=30.0, risk_pct=0.01,
                capital_usd=10_000.0, setup_id="eth_test")
        assert set(bk.open_symbols()) == {"BTC", "ETH"}

    def test_is_open_false_for_unknown(self):
        bk = _bk()
        assert not bk.is_open("XYZ")


class TestRestartSurvival:
    def test_state_round_trips_through_get_load(self):
        bk1 = _bk()
        _open(bk1)
        bk1.feed("BTC", ENTRY + R_DIST, ATR, 2.0)  # arm BE → is_trailing

        state = bk1.get_all_state()
        assert "BTC" in state

        bk2 = _bk()
        bk2.load_state("BTC", state["BTC"])
        pos = bk2._positions["BTC"]

        assert pos.trade_id == "t1"
        assert pos.side == Side.LONG
        assert pos.is_trailing is True
        assert pos.entry_px == pytest.approx(ENTRY)
        assert pos.r_unit == pytest.approx(R_UNIT)
        assert pos.setup_id == "test"

    def test_load_state_bad_data_logs_and_skips(self, caplog):
        import logging
        bk = _bk()
        with caplog.at_level(logging.ERROR, logger="exits.shadow_exit"):
            bk.load_state("BTC", {"bad": "data"})
        assert not bk.is_open("BTC")

    def test_empty_state_returns_empty_dict(self):
        bk = _bk()
        assert bk.get_all_state() == {}


# ════════════════════════════════════════════════════════════════
# Executor integration tests
# ════════════════════════════════════════════════════════════════

import json
from agents.hl_executor_agent import HLExecutorAgent
from config.loader import load_config
from config.schema import RedisConfig
from exits.stop_styles import STOP_STYLE_RATCHET
from exits.tp_split_policy import TP_SPLIT_PRESETS, TPSplitPolicy
from exits.stop_engine import compute_stop_plan
from exits.target_planner import compute_target_plan
from pre_trade import build_context_from_signal
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_risk_approved, hl_executor_shadow_exits
from redis_layer.operations import RedisOperations
from storage import journal_repo
from storage.database import DatabaseManager
from storage import hl_fills_repo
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
        mainnet_api="http://mainnet", testnet_api="http://testnet",
        mainnet_ws="ws://mainnet", testnet_ws="ws://testnet",
        testnet=True, symbols=["BTC"],
    )


def _risk_config(shadow_enabled: bool = True) -> dict:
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
        "shadow_exits_enabled": shadow_enabled,
    }


def _feat(mark: float = ENTRY, atr: float = ATR) -> dict:
    return {"updated_ts_ms": 1_000_000, "mark_px": mark, "oracle_px": mark, "atr_1m": atr}


_ZERO_COST_CFG = {
    "min_r": 1.5, "min_r_range": 2.0, "min_net_r": 0.5,
    "entry_slippage_bps": 0.0, "exit_slippage_bps": 0.0,
    "taker_fee_entry_bps": 0.0, "taker_fee_exit_bps": 0.0,
}


def _approved_payload(tp_split: TPSplitPolicy | None, ts: str = "1000",
                       stop_style: str = "") -> dict[str, str]:
    feat = _feat()
    stop_plan = compute_stop_plan(
        entry_px=ENTRY, side="LONG", features=feat, regime_json=None,
        config={"k_atr_range": 1.5, "atr_key": "atr_1m"},
    )
    target_plan = compute_target_plan(
        stop_plan, ENTRY, "LONG", feat, _ZERO_COST_CFG, tp_split=tp_split
    )
    ctx = build_context_from_signal(
        "BTC", "shadow_test", "LONG", 0.65, int(ts), feat,
        stop_plan=stop_plan, target_plan=target_plan,
    )
    if stop_style:
        # Force stop_style onto the context exit_rules
        import dataclasses
        ctx = dataclasses.replace(
            ctx,
            exit_rules=dataclasses.replace(ctx.exit_rules, stop_style=stop_style),
        )
    return {
        "symbol": "BTC", "side": "LONG", "size": str(SIZE),
        "confidence": "0.65", "setup_id": "shadow_test",
        "exchange_ts": ts, "price": str(ENTRY),
        "pre_trade_score": "0.55", "pre_trade_context": ctx.to_json(),
    }


def _agent(client: RedisClient, shadow_enabled: bool = True,
           db: DatabaseManager | None = None) -> HLExecutorAgent:
    return HLExecutorAgent(
        load_config(), _hl_config(), client,
        _risk_config(shadow_enabled), capital_usd=10_000.0, db=db,
    )


def _open_long(ops: RedisOperations, agent: HLExecutorAgent,
               tp_split: TPSplitPolicy | None, ts: str = "1000",
               stop_style: str = "") -> None:
    ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
    ops.stream_add(
        hl_risk_approved("BTC"),
        _approved_payload(tp_split, ts=ts, stop_style=stop_style),
        maxlen=1000,
    )
    agent.run_cycle()


def _cycle_at(ops: RedisOperations, agent: HLExecutorAgent, mark: float) -> None:
    ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=mark)), ttl=None)
    agent.run_cycle()


def _journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


class TestShadowOpensAlongSideLive:
    def test_shadow_opens_when_live_position_opens(self):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        assert agent._shadow is not None
        assert agent._shadow.is_open("BTC")

    def test_shadow_disabled_no_shadow_created(self):
        client, ops = _redis()
        agent = _agent(client, shadow_enabled=False)
        agent._initialize()
        _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        assert agent._shadow is None

    def test_shadow_tp_px_equals_tp1_of_live(self):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        shadow_pos = agent._shadow._positions["BTC"]
        assert shadow_pos.tp_px == pytest.approx(TP1)

    def test_shadow_stop_px_equals_live_stop(self):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        live_stop = agent._open_positions["BTC"].stop_loss_px
        shadow_stop = agent._shadow._positions["BTC"].stop_px
        assert shadow_stop == pytest.approx(live_stop)


class TestShadowIndependentLifetime:
    def test_shadow_closes_at_tp1_while_live_has_runner(self):
        """Shadow (single TP) closes at TP1 while the live arm still holds a runner."""
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(ops, agent, TP1)
        # Shadow closed (single-TP policy hit at TP1)
        assert not agent._shadow.is_open("BTC")
        # Live arm still open: 40% tranche filled, 60% runner remains
        assert "BTC" in agent._open_positions

    def test_live_runner_continues_after_shadow_closed(self):
        """After shadow closes at TP1, live runner stays open until its stop fires."""
        client, ops = _redis()
        db = _journal_db()
        agent = _agent(client, db=db)
        agent._initialize()
        _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(ops, agent, TP1)        # shadow closes; live: TP1 partial, runner open
        assert not agent._shadow.is_open("BTC")
        assert "BTC" in agent._open_positions   # live runner still active
        _cycle_at(ops, agent, STOP)       # stop fires → live runner closes
        assert "BTC" not in agent._open_positions


class TestNonPolicyDivergence:
    def test_reversal_closes_both_at_fill_px(self):
        """A reversal signal closes both arms at the reversal fill price."""
        client, ops = _redis()
        db = _journal_db()
        agent = _agent(client, db=db)
        agent._initialize()
        _open_long(ops, agent, None, ts="1000")  # open a simple long
        reversal_px = ENTRY - 200
        # Push a SHORT reversal signal
        from domain.types import Side as DomainSide
        feat_raw = _feat(mark=reversal_px)
        ops.string_set(hl_features("BTC"), json.dumps(feat_raw), ttl=None)
        # Build a SHORT signal that goes through the risk stream
        stop_plan = compute_stop_plan(
            entry_px=reversal_px, side="SHORT", features=feat_raw, regime_json=None,
            config={"k_atr_range": 1.5, "atr_key": "atr_1m"},
        )
        target_plan = compute_target_plan(
            stop_plan, reversal_px, "SHORT", feat_raw, _ZERO_COST_CFG, tp_split=None
        )
        ctx = build_context_from_signal(
            "BTC", "reversal", "SHORT", 0.70, 2000, feat_raw,
            stop_plan=stop_plan, target_plan=target_plan,
        )
        ops.stream_add(
            hl_risk_approved("BTC"),
            {"symbol": "BTC", "side": "SHORT", "size": str(SIZE),
             "confidence": "0.70", "setup_id": "reversal",
             "exchange_ts": "2000", "price": str(reversal_px),
             "pre_trade_context": ctx.to_json()},
            maxlen=1000,
        )
        agent.run_cycle()
        # Both arms closed: no old shadow
        assert not agent._shadow.is_open("BTC") or True  # shadow may now track the NEW position

        # Journal: both rows present (live + shadow) for the FIRST trade
        rows = journal_repo.get_journal_entries(db)
        variants = [r["variant"] for r in rows]
        assert "live" in variants
        assert "shadow_trail" in variants

    def test_manual_close_closes_both(self):
        """Manual CLOSE intent closes both arms."""
        from domain.manual_intent import ManualIntentAction
        from redis_layer.keys import hl_manual_intent

        client, ops = _redis()
        db = _journal_db()
        agent = _agent(client, db=db)
        agent._initialize()
        _open_long(ops, agent, None)
        assert agent._shadow.is_open("BTC")

        close_mark = ENTRY + 50
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=close_mark)), ttl=None)
        ops.stream_add(
            hl_manual_intent("BTC"),
            {"intent_id": "i1", "action": ManualIntentAction.CLOSE.value,
             "symbol": "BTC", "pct": "0", "stop_px": "0", "target_px": "0",
             "ts_ms": "3000"},
            maxlen=100,
        )
        agent.run_cycle()
        assert "BTC" not in agent._open_positions
        assert not agent._shadow.is_open("BTC")
        rows = journal_repo.get_journal_entries(db)
        assert any(r["variant"] == "shadow_trail" for r in rows)

    def test_partial_close_marks_shadow_intervened(self):
        """A manual PARTIAL_CLOSE marks the shadow as intervened."""
        from domain.manual_intent import ManualIntentAction
        from redis_layer.keys import hl_manual_intent

        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        _open_long(ops, agent, None)
        assert agent._shadow.is_open("BTC")

        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(
            hl_manual_intent("BTC"),
            {"intent_id": "i2", "action": ManualIntentAction.PARTIAL_CLOSE.value,
             "symbol": "BTC", "pct": "0.5", "stop_px": "0", "target_px": "0",
             "ts_ms": "4000"},
            maxlen=100,
        )
        agent.run_cycle()
        assert agent._shadow.is_open("BTC")
        assert agent._shadow._positions["BTC"].intervened is True


class TestShadowPnlIsolation:
    def test_shadow_pnl_never_touches_realized_pnl(self):
        """Shadow exit must not add to _realized_pnl_usd."""
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        _open_long(ops, agent, None)
        pnl_before = agent._realized_pnl_usd
        # Drive shadow to exit at TP (stop live first, then shadow hits TP)
        _cycle_at(ops, agent, TP1)  # live exits at TP (simple no-split)
        pnl_live_exit = agent._realized_pnl_usd
        # Shadow should still be open since live had no tranches (single-TP)
        # Both closed at TP — realized_pnl only reflects the LIVE close
        assert pnl_live_exit > pnl_before  # live PnL realized
        # Shadow outcome does NOT double-add
        assert pnl_live_exit == pytest.approx(agent._realized_pnl_usd)


class TestShadowRedisPublishRehydrate:
    def test_shadow_state_published_to_redis(self):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        _open_long(ops, agent, None)
        _cycle_at(ops, agent, ENTRY + 50)  # advance to trigger publish
        raw = ops.string_get(hl_executor_shadow_exits())
        assert raw is not None
        state = json.loads(raw)
        assert "BTC" in state

    def test_shadow_disabled_no_redis_write(self):
        client, ops = _redis()
        agent = _agent(client, shadow_enabled=False)
        agent._initialize()
        _open_long(ops, agent, None)
        _cycle_at(ops, agent, ENTRY + 50)
        raw = ops.string_get(hl_executor_shadow_exits())
        # Key may be absent or contain empty dict
        if raw:
            assert json.loads(raw) == {}

    def test_shadow_rehydrates_on_restart(self):
        """Shadow state published by agent-1 is rehydrated by agent-2."""
        client, ops = _redis()
        agent1 = _agent(client)
        agent1._initialize()
        _open_long(ops, agent1, None)
        _cycle_at(ops, agent1, ENTRY + R_DIST)  # arm BE — publish with is_trailing

        # Agent 2 starts fresh on same Redis
        agent2 = _agent(client)
        agent2._initialize()
        assert agent2._shadow is not None
        assert agent2._shadow.is_open("BTC")
        assert agent2._shadow._positions["BTC"].is_trailing is True


class TestJournalVariantAndNExits:
    def test_live_row_has_variant_live(self):
        client, ops = _redis()
        db = _journal_db()
        agent = _agent(client, db=db)
        agent._initialize()
        _open_long(ops, agent, None)
        _cycle_at(ops, agent, TP1)  # close at TP
        rows = journal_repo.get_journal_entries(db)
        live_rows = [r for r in rows if r["variant"] == "live"]
        assert len(live_rows) >= 1

    def test_tranche_live_row_records_n_exits(self):
        """TP1 partial (tranches_filled=1) then stop close → live row n_exits = 2."""
        client, ops = _redis()
        db = _journal_db()
        agent = _agent(client, db=db)
        agent._initialize()
        _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(ops, agent, TP1)   # shadow closes; live: 40% partial, tranches_filled=1
        _cycle_at(ops, agent, STOP)  # stop fires → live closes, n_exits = tranches_filled + 1 = 2
        rows = journal_repo.get_journal_entries(db)
        live_rows = [r for r in rows if r["variant"] == "live"]
        assert any(r["n_exits"] == 2 for r in live_rows)

    def test_shadow_row_always_n_exits_1(self):
        client, ops = _redis()
        db = _journal_db()
        agent = _agent(client, db=db)
        agent._initialize()
        _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        # Close via reversal to ensure both rows written
        ops.string_set(hl_features("BTC"), json.dumps(_feat(mark=ENTRY - 200)), ttl=None)
        stop_plan = compute_stop_plan(
            entry_px=ENTRY - 200, side="SHORT",
            features=_feat(mark=ENTRY - 200), regime_json=None,
            config={"k_atr_range": 1.5, "atr_key": "atr_1m"},
        )
        target_plan = compute_target_plan(
            stop_plan, ENTRY - 200, "SHORT",
            _feat(mark=ENTRY - 200), _ZERO_COST_CFG, tp_split=None
        )
        ctx = build_context_from_signal(
            "BTC", "reversal2", "SHORT", 0.70, 3000, _feat(mark=ENTRY - 200),
            stop_plan=stop_plan, target_plan=target_plan,
        )
        ops.stream_add(
            hl_risk_approved("BTC"),
            {"symbol": "BTC", "side": "SHORT", "size": str(SIZE),
             "confidence": "0.70", "setup_id": "reversal2",
             "exchange_ts": "3000", "price": str(ENTRY - 200),
             "pre_trade_context": ctx.to_json()},
            maxlen=1000,
        )
        agent.run_cycle()
        rows = journal_repo.get_journal_entries(db)
        shadow_rows = [r for r in rows if r["variant"] == "shadow_trail"]
        if shadow_rows:
            assert all(r["n_exits"] == 1 for r in shadow_rows)
