"""Unit tests for HLExecutorAgent and HL execution stream consumption."""

from __future__ import annotations

import ast
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent, _OpenPosition
from config.app_timezone import current_trading_day
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from pre_trade import build_context_from_signal
from redis_layer.client import RedisClient
from redis_layer.keys import (
    hl_circuit_breaker_state,
    hl_executor_paused,
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_executor_reset_request,
    hl_executor_session_baseline,
    hl_features,
    hl_kill_switch,
    hl_monitoring_metrics,
    hl_risk_approved,
    hl_trade_log,
    system_health,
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
    }


def _feat() -> dict:
    return {
        "updated_ts_ms": 1_000_000,
        "mark_px": 50_000.0,
        "oracle_px": 50_000.0,
        "atr_1m": 100.0,
    }


def _approved_payload(setup: str = "s1", ts: str = "1000", size: str = "0.01") -> dict[str, str]:
    ctx = build_context_from_signal("BTC", setup, "LONG", 0.65, int(ts), _feat())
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


def _approved_short(setup: str = "short1", ts: str = "1000", size: str = "0.01") -> dict[str, str]:
    """Minimal SHORT approval (no pre-trade context — exercises the reversal path)."""
    return {
        "symbol": "BTC",
        "side": "SHORT",
        "size": size,
        "confidence": "0.65",
        "setup_id": setup,
        "exchange_ts": ts,
        "price": "50000",
    }


@pytest.fixture
def global_config():
    return load_config()


class TestHLExecutorAgent:
    def test_lifecycle_heartbeat(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()  # starts heartbeat via concern
        time.sleep(0.25)
        hb = ops.string_get(system_health("hl_executor"))
        assert hb is not None
        assert "hl_executor" in hb
        agent._heartbeat.stop()

    def test_consume_and_fill_writes_trade_log(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()
        keys = [k for k in ops._r.keys("hl:trade_log:*")]
        assert len(keys) >= 1

    def test_init_skips_stale_risk_approved_backlog(self, global_config):
        """After restart, executor must not replay old stream entries (trips circuit breaker)."""
        client, ops = _redis()
        ops.stream_add(
            hl_risk_approved("BTC"),
            _approved_payload(setup="old", ts="1"),
            maxlen=1000,
        )
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(
            hl_risk_approved("BTC"),
            _approved_payload(setup="new", ts="999999"),
            maxlen=1000,
        )
        agent.run_cycle()
        keys = [k for k in ops._r.keys("hl:trade_log:*")]
        assert len(keys) >= 1
        tid = keys[0].split(":")[-1]
        h = ops.hash_get(hl_trade_log(tid))
        assert h.get("setup_id") == "new"

    def test_position_tracking_redis(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()
        raw = ops.string_get(hl_executor_positions())
        assert raw
        data = json.loads(raw)
        assert "BTC" in data
        assert float(data["BTC"]["size"]) > 0

    def test_pnl_tracking_redis(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()
        pnl_raw = ops.string_get(hl_executor_realized_pnl())
        assert pnl_raw is not None
        float(pnl_raw)

    def test_circuit_breaker_tripped_rejects(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        for _ in range(6):
            agent._circuit_breaker.record_reject()
        assert agent._circuit_breaker.is_tripped()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="2000"), maxlen=1000)
        agent.run_cycle()
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1
        assert HLKillSwitch(ops).is_active()

    def test_kill_switch_skips_execution(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        HLKillSwitch(ops).activate("t")
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="3000"), maxlen=1000)
        agent.run_cycle()
        assert not [k for k in ops._r.keys("hl:trade_log:*")]

    def test_trade_log_fields(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="4000"), maxlen=1000)
        agent.run_cycle()
        trade_keys = list(ops._r.keys("hl:trade_log:*"))
        assert trade_keys
        tid = trade_keys[0].split(":")[-1]
        h = ops.hash_get(hl_trade_log(tid))
        for field in (
            "trade_id",
            "symbol",
            "side",
            "size",
            "fill_px",
            "slippage_bps",
            "setup_id",
            "confidence",
            "exchange_ts",
            "filled_ts",
            "capital_usd",
            "pre_trade_score",
            "pre_trade_context",
        ):
            assert field in h, f"missing {field}"

    def test_sqlite_insert_called(self, global_config):
        client, ops = _redis()
        db = MagicMock()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
            db=db,
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="5000"), maxlen=1000)
        with patch("agents.hl_executor_agent.hl_fills_repo.insert_hl_fill") as ins:
            agent.run_cycle()
            assert ins.called

    def test_incremental_consumption(self, global_config):
        """The cursor advances past every consumed entry — including same-side
        re-fires collapsed by the anti-churn dedup — so a second cycle reprocesses
        nothing. Three rapid same-side LONG approvals open one position; the 2nd/3rd
        are churn-suppressed, not re-filled on the next cycle."""
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        for i, ts in enumerate(("6001", "6002", "6003")):
            ops.stream_add(
                hl_risk_approved("BTC"),
                _approved_payload(setup=f"e{i}", ts=ts, size="0.02"),
                maxlen=1000,
            )
        agent.run_cycle()
        n1 = len(list(ops._r.keys("hl:trade_log:*")))
        assert n1 == 1  # same-side dedup: first opens, e1/e2 suppressed
        agent.run_cycle()
        n2 = len(list(ops._r.keys("hl:trade_log:*")))
        assert n2 == 1  # cursor already past all three → nothing reprocessed

    def test_no_features_rejects(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
            capital_usd=10_000.0,
        )
        agent._initialize()
        ops.delete(hl_circuit_breaker_state())
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="7000"), maxlen=1000)
        agent.run_cycle()
        assert not [k for k in ops._r.keys("hl:trade_log:*")]
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) >= 1

    def test_cycle_interval_one_second(self, global_config):
        client, ops = _redis()
        agent = HLExecutorAgent(
            global_config,
            _hl_config(),
            client,
            _risk_config(),
        )
        assert agent._get_cycle_interval_sec() == 1.0


class TestSessionDrawdownPause:
    """Story 221 — session-drawdown auto-pause owned by the executor."""

    def _agent(self, ops_client, capital: float = 10_000.0) -> HLExecutorAgent:
        return HLExecutorAgent(
            load_config(),
            _hl_config(),
            ops_client,
            _risk_config(),
            capital_usd=capital,
        )

    def test_baseline_recorded_on_first_fill_of_day(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()
        # A fill occurred.
        assert [k for k in ops._r.keys("hl:trade_log:*")]
        # Baseline persisted with today's Amsterdam trading-day date prefix and a float equity.
        raw = ops.string_get(hl_executor_session_baseline())
        assert raw is not None
        today = str(current_trading_day())
        assert raw.startswith(today + "|")
        float(raw.split("|", 1)[1])  # parses as float
        # In-memory baseline captured.
        assert agent._session_baseline_equity is not None

    def test_no_pause_when_within_threshold(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()
        # Second cycle: no adverse move, mark unchanged → no drawdown.
        agent.run_cycle()
        assert ops.string_get(hl_executor_paused()) is None

    def test_pause_flag_set_with_ttl_on_breach(self, global_config):
        client, ops = _redis()
        agent = self._agent(client, capital=10_000.0)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()  # baseline recorded at equity 0.0
        assert agent._session_baseline_equity == pytest.approx(0.0)
        # Drive equity far underwater via an open LONG whose mark is well below entry.
        # unrealized = (mark - entry) * size = (50_000 - 60_000) * 0.1 = -1_000
        # dd = baseline(0.0) - (-1_000) = 1_000 >= 0.02 * 10_000 = 200 → pause.
        agent._open_positions["BTC"] = _OpenPosition(
            symbol="BTC", side=Side.LONG, size=0.1, entry_px=60_000.0
        )
        agent.run_cycle()
        assert ops.string_get(hl_executor_paused()) == "1"
        ttl = ops._r.ttl("hl:executor:paused")
        assert ttl > 0
        # TTL is seconds-to-Amsterdam-midnight; on normal days ≤ 86400, on fall-back
        # day ≤ 90000 (25h). We cap at 25h to accommodate DST fall-back.
        assert ttl <= 90_000

    def test_pause_flag_set_via_direct_guard_no_positions(self, global_config):
        """Deterministic alt path: realized loss alone, baseline set in-memory."""
        client, ops = _redis()
        agent = self._agent(client, capital=10_000.0)
        agent._initialize()
        today = str(current_trading_day())
        agent._session_baseline_equity = 0.0
        agent._session_trading_day = today
        agent._realized_pnl_usd = -200.0  # exactly at threshold (>= breach)
        agent._session_drawdown_guard()
        assert ops.string_get(hl_executor_paused()) == "1"

    def test_restart_re_reads_persisted_baseline(self, global_config):
        client, ops = _redis()
        # Seed a same Amsterdam trading-day persisted baseline directly in fakeredis.
        today = str(current_trading_day())
        ops.string_set(hl_executor_session_baseline(), f"{today}|123.5", ttl=3600)
        # Fresh agent on the same server — no in-memory baseline yet.
        agent = self._agent(client)
        agent._initialize()
        assert agent._session_baseline_equity is None
        agent._session_drawdown_guard()  # first guard call adopts persisted value
        assert agent._session_baseline_equity == pytest.approx(123.5)
        assert agent._session_trading_day == today
        # No re-baseline write — value still matches what was seeded.
        raw = ops.string_get(hl_executor_session_baseline())
        assert raw == f"{today}|123.5"

    def test_stale_day_baseline_ignored(self, global_config):
        client, ops = _redis()
        # Yesterday's date prefix → must NOT be adopted.
        ops.string_set(
            hl_executor_session_baseline(), "2000-01-01|999.0", ttl=3600
        )
        agent = self._agent(client)
        agent._initialize()
        agent._session_drawdown_guard()
        # Stale baseline ignored → no baseline adopted → no pause.
        assert agent._session_baseline_equity is None
        assert ops.string_get(hl_executor_paused()) is None

    @pytest.mark.parametrize(
        "trading_day, expect_paused",
        [
            ("today", "1"),  # same-day breach → still pauses (guard must keep working)
            ("prior", None),  # prior-day breach, no fills → auto-resumes (deadlock fixed)
        ],
    )
    def test_drawdown_guard_releases_at_amsterdam_day_boundary(
        self, global_config, trading_day, expect_paused
    ):
        """A session that ended >2% down must AUTO-RESUME at the next Amsterdam midnight.

        The guard re-baselines on the cycle clock (not gated behind a fill), so a
        stale prior-day baseline can no longer re-arm hl:executor:paused every
        midnight while risk vetoes every entry (the 2026-07-05 self-deadlock).
        """
        client, ops = _redis()
        agent = self._agent(client, capital=10_000.0)
        agent._initialize()
        today = str(current_trading_day())
        day = today if trading_day == "today" else "2000-01-01"
        # Simulate a pause latched from a >2%-down session, still armed at rollover.
        ops.string_set(hl_executor_paused(), "1", ttl=3600)
        agent._session_baseline_equity = 0.0
        agent._session_trading_day = day
        agent._realized_pnl_usd = -300.0  # well past the -200 (2%) breach
        agent._session_drawdown_guard()
        assert ops.string_get(hl_executor_paused()) == expect_paused

    def test_day_rollover_resets_baseline_then_rearms_only_on_new_breach(
        self, global_config
    ):
        """Rollover drops the in-memory baseline (not a permanent disable): a genuine
        NEW same-day breach after rollover can still arm the pause."""
        client, ops = _redis()
        agent = self._agent(client, capital=10_000.0)
        agent._initialize()
        agent._session_baseline_equity = 0.0
        agent._session_trading_day = "2000-01-01"  # stale → forces rollover
        agent._realized_pnl_usd = -300.0
        agent._session_drawdown_guard()
        today = str(current_trading_day())
        assert agent._session_trading_day == today
        assert agent._session_baseline_equity is None
        assert ops.string_get(hl_executor_paused()) is None
        # A fresh same-day baseline that then breaches must still pause.
        agent._session_baseline_equity = 0.0
        agent._realized_pnl_usd = -250.0
        agent._session_drawdown_guard()
        assert ops.string_get(hl_executor_paused()) == "1"

    def test_reset_request_marker_clears_active_same_day_pause(self, global_config):
        """The operator reset-halt path drops a reset-request marker; the executor
        consumes it and clears its in-memory baseline so a same-day pause actually
        releases (pre-fix the guard re-armed within ~1s from the in-memory baseline)."""
        client, ops = _redis()
        agent = self._agent(client, capital=10_000.0)
        agent._initialize()
        today = str(current_trading_day())
        ops.string_set(hl_executor_paused(), "1", ttl=3600)
        agent._session_baseline_equity = 0.0
        agent._session_trading_day = today
        agent._realized_pnl_usd = -300.0
        # Without the marker, a same-day breach re-arms (baseline still valid).
        agent._session_drawdown_guard()
        assert ops.string_get(hl_executor_paused()) == "1"
        # Operator reset drops a marker → next cycle clears pause + baseline + marker.
        ops.string_set(hl_executor_reset_request(), "1", ttl=30)
        agent._session_drawdown_guard()
        assert ops.string_get(hl_executor_paused()) is None
        assert agent._session_baseline_equity is None
        assert ops.string_get(hl_executor_reset_request()) is None  # consumed

    def test_heartbeat_unchanged_after_guard(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
        agent.run_cycle()
        time.sleep(0.25)
        hb = ops.string_get(system_health("hl_executor"))
        assert hb is not None
        assert "hl_executor" in hb
        agent._heartbeat.stop()

    def test_guard_survives_unreadable_features(self, global_config):
        """Open symbol with missing/corrupt features → guard treats as 0 unrealized, never raises."""
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        today = str(current_trading_day())
        agent._session_baseline_equity = 0.0
        agent._session_trading_day = today
        # Open position but corrupt features for that symbol.
        agent._open_positions["BTC"] = _OpenPosition(
            symbol="BTC", side=Side.LONG, size=0.1, entry_px=50_000.0
        )
        ops.string_set(hl_features("BTC"), "not-json", ttl=None)
        # Must not raise, and run_cycle keeps heartbeating.
        agent.run_cycle()
        time.sleep(0.25)
        hb = ops.string_get(system_health("hl_executor"))
        assert hb is not None


class TestHLExecutorJournal:
    """Story 01 — executor wires the in-process MAE/MFE trade journal."""

    def _agent(self, client, **kwargs) -> HLExecutorAgent:
        return HLExecutorAgent(
            load_config(), _hl_config(), client, _risk_config(), capital_usd=10_000.0, **kwargs
        )

    def test_executor_opens_journal_on_fill(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="8001"), maxlen=1000)
        agent.run_cycle()
        tid = agent._open_trade_ids["BTC"]
        assert agent._journal.is_open(tid)

    def test_executor_samples_journal_each_cycle(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts="8101"), maxlen=1000)
        agent.run_cycle()  # opens one position
        with patch.object(agent._journal, "sample", wraps=agent._journal.sample) as spy:
            agent.run_cycle()
            agent.run_cycle()
            agent.run_cycle()
        assert spy.call_count == 3  # one open position sampled once per cycle

    def test_executor_closes_journal_on_reversal(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(
            hl_risk_approved("BTC"), _approved_payload(setup="long1", ts="8201"), maxlen=1000
        )
        agent.run_cycle()
        long_tid = agent._open_trade_ids["BTC"]
        assert agent._journal.is_open(long_tid)

        ops.stream_add(hl_risk_approved("BTC"), _approved_short(ts="8202"), maxlen=1000)
        agent.run_cycle()  # reversal: SHORT closes the LONG journal entry
        assert not agent._journal.is_open(long_tid)
        short_tid = agent._open_trade_ids["BTC"]
        assert short_tid != long_tid
        assert agent._journal.is_open(short_tid)

    def test_executor_persists_closed_trade_to_sqlite(self, global_config):
        from storage import hl_fills_repo, journal_repo
        from storage.database import DatabaseManager

        client, ops = _redis()
        db = DatabaseManager(":memory:")
        hl_fills_repo.initialize(db)
        agent = self._agent(client, db=db)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(
            hl_risk_approved("BTC"), _approved_payload(setup="long1", ts="8301"), maxlen=1000
        )
        agent.run_cycle()
        ops.stream_add(hl_risk_approved("BTC"), _approved_short(ts="8302"), maxlen=1000)
        agent.run_cycle()  # reversal closes + persists the LONG

        rows = journal_repo.get_journal_entries(db)
        assert len(rows) == 1
        assert rows[0]["side"] == "LONG"
        assert rows[0]["exit_reason"] == "reversal_signal"


class TestAntiChurnGuard:
    """Mean-reversion whipsaw fix: the executor suppresses same-side re-fires and
    too-soon reversals so the stateless strategy can't churn open->FULL_EXIT every
    cycle. Protective stop/target/flatten exits are never gated by these guards.
    """

    def _agent(self, client, **risk_overrides) -> HLExecutorAgent:
        cfg = {**_risk_config(), **risk_overrides}
        return HLExecutorAgent(
            load_config(), _hl_config(), client, cfg, capital_usd=10_000.0
        )

    def _open_long(self, agent, ops, ts: str = "1000") -> str:
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts=ts), maxlen=1000)
        agent.run_cycle()
        return agent._open_positions["BTC"].trade_id

    def test_fix_same_side_signal_does_not_reopen(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)  # min_hold defaults to 0 — same-side dedup is always on
        agent._initialize()
        long_tid = self._open_long(agent, ops, ts="1000")
        # A second same-side LONG approval must NOT close+reopen the position.
        ops.stream_add(
            hl_risk_approved("BTC"), _approved_payload(setup="dup", ts="1001"), maxlen=1000
        )
        agent.run_cycle()
        assert agent._open_positions["BTC"].trade_id == long_tid  # same position, untouched
        assert len(list(ops._r.keys("hl:trade_log:*"))) == 1      # no second fill
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("churn_suppressed_total", 0) or 0) == 1

    def test_fix_suppressed_signal_is_not_a_reject(self, global_config):
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._open_long(agent, ops, ts="1000")
        ops.stream_add(
            hl_risk_approved("BTC"), _approved_payload(setup="dup", ts="1001"), maxlen=1000
        )
        agent.run_cycle()
        # A churn skip is intentional — it must never count as a reject or trip the kill switch.
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("rejects_total", 0) or 0) == 0
        assert HLKillSwitch(ops).is_active() is False

    def test_fix_reversal_within_min_hold_is_suppressed(self, global_config):
        client, ops = _redis()
        agent = self._agent(client, min_hold_sec=30)
        agent._initialize()
        long_tid = self._open_long(agent, ops, ts="1000")
        agent._open_positions["BTC"].filled_ts = time.time()  # just opened
        # An opposite-side SHORT before min_hold elapsed is whipsaw → reversal suppressed.
        ops.stream_add(hl_risk_approved("BTC"), _approved_short(ts="1001"), maxlen=1000)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        assert pos.side == Side.LONG
        assert pos.trade_id == long_tid

    def test_fix_reversal_after_min_hold_proceeds(self, global_config):
        client, ops = _redis()
        agent = self._agent(client, min_hold_sec=30)
        agent._initialize()
        long_tid = self._open_long(agent, ops, ts="1000")
        agent._open_positions["BTC"].filled_ts = time.time() - 60  # held past min_hold
        ops.stream_add(hl_risk_approved("BTC"), _approved_short(ts="1001"), maxlen=1000)
        agent.run_cycle()
        pos = agent._open_positions["BTC"]
        assert pos.side == Side.SHORT        # genuine reversal honored
        assert pos.trade_id != long_tid

    def test_fix_stop_hit_fires_regardless_of_min_hold(self, global_config):
        client, ops = _redis()
        agent = self._agent(client, min_hold_sec=30)
        agent._initialize()
        self._open_long(agent, ops, ts="1000")
        pos = agent._open_positions["BTC"]
        pos.filled_ts = time.time()  # fresh — min_hold would block a *reversal*, not a stop
        below = pos.stop_loss_px - 10
        ops.string_set(
            hl_features("BTC"),
            json.dumps({**_feat(), "mark_px": below, "oracle_px": below}),
            ttl=None,
        )
        agent.run_cycle()
        assert "BTC" not in agent._open_positions  # protective stop path is never gated


class TestOrderIntentRouting:
    """Maker execution spike — order_intent knob routes to maker or taker path.

    TAKER_IOC (default): existing paper path, fills immediately on current cycle.
    MAKER_POST_ONLY: enqueues a pending resting limit; fills only when mark crosses it.

    The synthetic L2 sets bid=ask=mid=mark_px, so a LONG maker limit at bid=mark
    fills at the boundary in the same cycle. Tests verify ROUTING, not fill absence.
    """

    def _agent(self, client, **risk_overrides) -> HLExecutorAgent:
        cfg = {**_risk_config(), **risk_overrides}
        return HLExecutorAgent(load_config(), _hl_config(), client, cfg)

    def _publish_and_cycle(self, ops, agent, ts: str = "5001") -> None:
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        ops.stream_add(hl_risk_approved("BTC"), _approved_payload(ts=ts))
        agent.run_cycle()

    def test_taker_ioc_default_fills_via_taker_path(self, global_config):
        # Default TAKER_IOC: position present and maker_fills_total stays at 0.
        client, ops = _redis()
        agent = self._agent(client)
        agent._initialize()
        self._publish_and_cycle(ops, agent)
        positions_raw = ops.string_get(hl_executor_positions())
        positions = json.loads(positions_raw) if positions_raw else {}
        assert "BTC" in positions
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("maker_fills_total", 0) or 0) == 0

    def test_maker_post_only_routes_fill_through_maker_path(self, global_config):
        # MAKER_POST_ONLY: fill routed via maker path → maker_fills_total increments.
        # (With synthetic L2 bid==mark, the boundary fill happens on same cycle.)
        client, ops = _redis()
        agent = self._agent(client, order_intent="MAKER_POST_ONLY", maker_fill_max_wait_sec=30.0)
        agent._initialize()
        self._publish_and_cycle(ops, agent, ts="5002")
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("maker_fills_total", 0) or 0) >= 1

    def test_maker_pending_order_clears_on_expiry(self, global_config):
        # Inject an already-expired pending order directly, then run a cycle.
        # After the cycle, the pending order should be cleared (maker_misses_total ≥ 1).
        client, ops = _redis()
        agent = self._agent(client, order_intent="MAKER_POST_ONLY", maker_fill_max_wait_sec=30.0)
        agent._initialize()
        ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
        # Inject an expired pending maker order with placed_at far in the past.
        from agents.hl_executor_agent import _PendingMaker
        from domain.types import Side as DomainSide
        from strategy.base import Signal as Sig
        dummy_signal = Sig(
            symbol="BTC", side=DomainSide.LONG, size=0.01,
            confidence=0.65, setup_id="test", exchange_ts=5003
        )
        agent._pending_makers["BTC"] = _PendingMaker(
            signal=dummy_signal,
            pre_ctx=None,
            pre_trade_score=None,
            features=_feat(),
            limit_px=50_000.0,
            placed_at=time.time() - 1000.0,  # well past the 30s max_wait
        )
        agent.run_cycle()
        assert "BTC" not in agent._pending_makers
        m = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(m.get("maker_misses_total", 0) or 0) >= 1

    def test_taker_ioc_default_confirmed(self, global_config):
        # No order_intent in config → default _ORDER_INTENT_TAKER.
        client, ops = _redis()
        agent = self._agent(client)
        assert agent._order_intent == "TAKER_IOC"


def test_track_boundary_no_contracts_in_hl_executor_agent():
    root = Path(__file__).resolve().parents[2] / "src" / "agents" / "hl_executor_agent.py"
    tree = ast.parse(root.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] == "contracts":
                pytest.fail("hl_executor_agent imports contracts")
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "contracts":
                    pytest.fail("hl_executor_agent imports contracts")
