"""Tests for M3.1 HLAllocatorAgent — slow-loop agent wiring.

TDD: written before implementation (src/agents/hl_allocator_agent.py).
Uses fakeredis + tmp sqlite. Gate: make test-hl + make lint.
"""
from __future__ import annotations

import json
import sqlite3
import time
from unittest.mock import MagicMock, patch

import fakeredis
import pytest

from agents.hl_allocator_agent import HLAllocatorAgent
from allocator.config import AllocationConfig
from redis_layer.client import RedisClient
from redis_layer.keys import hl_allocator_config, regime_current
from redis_layer.operations import RedisOperations


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_redis_client() -> RedisClient:
    fake = fakeredis.FakeRedis(decode_responses=True)
    client = MagicMock(spec=RedisClient)
    client.client = fake
    return client


def _make_global_config() -> MagicMock:
    cfg = MagicMock()
    cfg.system.heartbeat_interval_sec = 1
    cfg.system.heartbeat_ttl_sec = 5
    cfg.system.redis_reconnect_base_delay_sec = 0.1
    cfg.system.redis_reconnect_max_delay_sec = 1.0
    return cfg


def _make_hl_config(symbols=None) -> MagicMock:
    hl = MagicMock()
    hl.symbols = symbols or ["BTC"]
    return hl


def _base_risk_config(enabled: bool = True) -> dict:
    return {
        "allocator_enabled": enabled,
        "allocator_interval_sec": 300.0,
        "allocator_min_weight_share_of_equal": 0.25,
        "allocator_max_concurrent_strategies": 3,
        "allocator_family_overrides": {},
        "allocator_regime_rules": {
            "TRENDING": ["hl_trend_continuation", "hl_breakout"],
            "RANGE": ["hl_mean_reversion"],
            "VOLATILE": [],
            "unknown": ["hl_trend_continuation", "hl_mean_reversion", "hl_breakout"],
        },
        "allocator_tilt_min_multiplier": 0.5,
        "allocator_tilt_max_multiplier": 1.5,
        "allocator_min_sample": 10,
    }


def _make_db_manager(tmp_path) -> MagicMock:
    """Return a mock DatabaseManager that returns empty rows from journal queries."""
    db = MagicMock()
    return db


def _make_agent(
    redis_client: RedisClient,
    hl_config: MagicMock,
    risk_config: dict,
    db,
) -> HLAllocatorAgent:
    global_cfg = _make_global_config()
    return HLAllocatorAgent(
        config=global_cfg,
        hl_config=hl_config,
        redis_client=redis_client,
        risk_config=risk_config,
        db=db,
    )


# ---------------------------------------------------------------------------
# allocator_enabled=False → floor config published, no journal read
# ---------------------------------------------------------------------------

class TestAllocatorDisabled:
    def test_disabled_publishes_floor_config(self, tmp_path):
        redis_client = _make_redis_client()
        redis_ops = RedisOperations(redis_client)
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)

        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=False), db)

        # Patch is_data_fresh to return True so data-staleness check passes
        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=True):
            agent.run_cycle()

        raw = redis_ops.string_get(hl_allocator_config())
        assert raw is not None, "Should publish even when disabled"
        cfg = AllocationConfig.from_json(raw)
        assert cfg.source == "floor"

    def test_disabled_does_not_call_journal(self, tmp_path):
        redis_client = _make_redis_client()
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)

        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=False), db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=True):
            with patch("agents.hl_allocator_agent.journal_repo") as mock_journal:
                agent.run_cycle()
                mock_journal.get_expectancy_by_setup.assert_not_called()


# ---------------------------------------------------------------------------
# allocator_enabled=True + regime seeded → deterministic publish
# ---------------------------------------------------------------------------

class TestAllocatorEnabled:
    def test_enabled_publishes_deterministic_config(self, tmp_path):
        redis_client = _make_redis_client()
        redis_ops = RedisOperations(redis_client)
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)

        # Seed regime key for BTC
        regime_payload = json.dumps({
            "regime": "TRENDING",
            "adx": 30.0,
            "atr_pct": 1.5,
            "atr_percentile": 0.6,
            "confidence": 0.75,
            "symbol": "BTC",
            "ts_ms": int(time.time() * 1000),
        })
        redis_ops.string_set(regime_current("BTC"), regime_payload)

        # DB returns empty — no metrics
        db.execute = MagicMock(return_value=MagicMock(fetchall=MagicMock(return_value=[])))

        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=True), db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=True):
            with patch("agents.hl_allocator_agent.journal_repo") as mock_journal:
                mock_journal.get_expectancy_by_setup.return_value = []
                agent.run_cycle()

        raw = redis_ops.string_get(hl_allocator_config())
        assert raw is not None
        cfg = AllocationConfig.from_json(raw)
        assert cfg.source == "deterministic"

    def test_enabled_trending_regime_activates_trend_setups(self, tmp_path):
        redis_client = _make_redis_client()
        redis_ops = RedisOperations(redis_client)
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)

        redis_ops.string_set(regime_current("BTC"), json.dumps({
            "regime": "TRENDING",
            "adx": 28.0, "atr_pct": 1.0, "atr_percentile": 0.5,
            "confidence": 0.7, "symbol": "BTC",
            "ts_ms": int(time.time() * 1000),
        }))

        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=True), db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=True):
            with patch("agents.hl_allocator_agent.journal_repo") as mock_journal:
                mock_journal.get_expectancy_by_setup.return_value = []
                agent.run_cycle()

        raw = redis_ops.string_get(hl_allocator_config())
        cfg = AllocationConfig.from_json(raw)
        assert cfg.is_active("hl_trend_continuation") is True
        assert cfg.is_active("hl_breakout") is True
        assert cfg.is_active("hl_mean_reversion") is False

    def test_enabled_no_regime_key_falls_back_to_unknown(self, tmp_path):
        redis_client = _make_redis_client()
        redis_ops = RedisOperations(redis_client)
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)

        # No regime key set — redis returns None
        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=True), db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=True):
            with patch("agents.hl_allocator_agent.journal_repo") as mock_journal:
                mock_journal.get_expectancy_by_setup.return_value = []
                agent.run_cycle()

        raw = redis_ops.string_get(hl_allocator_config())
        cfg = AllocationConfig.from_json(raw)
        assert cfg.source == "deterministic"
        # unknown regime → all active
        assert cfg.is_active("hl_trend_continuation") is True
        assert cfg.is_active("hl_mean_reversion") is True


# ---------------------------------------------------------------------------
# Stale data → no publish (or last config retained); never raises
# ---------------------------------------------------------------------------

class TestStalenessGuard:
    def test_stale_data_skips_publish(self, tmp_path):
        redis_client = _make_redis_client()
        redis_ops = RedisOperations(redis_client)
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)

        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=True), db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=False):
            agent.run_cycle()

        raw = redis_ops.string_get(hl_allocator_config())
        assert raw is None, "Should not publish when data is stale"

    def test_stale_data_does_not_raise(self, tmp_path):
        redis_client = _make_redis_client()
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)

        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=True), db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=False):
            agent.run_cycle()  # must not raise


# ---------------------------------------------------------------------------
# Cycle interval and basic config retrieval
# ---------------------------------------------------------------------------

class TestCycleInterval:
    def test_interval_from_config(self, tmp_path):
        redis_client = _make_redis_client()
        hl_config = _make_hl_config()
        cfg = _base_risk_config()
        cfg["allocator_interval_sec"] = 120.0
        db = _make_db_manager(tmp_path)

        agent = _make_agent(redis_client, hl_config, cfg, db)
        # The agent's loop runs at the FAST regime-poll cadence (WI-2); the slow
        # journal tilt is gated INSIDE the cycle by allocator_interval_sec.
        assert agent._get_cycle_interval_sec() == 60.0

    def test_regime_poll_sec_from_config(self, tmp_path):
        redis_client = _make_redis_client()
        hl_config = _make_hl_config()
        cfg = _base_risk_config()
        cfg["allocator_regime_poll_sec"] = 30.0
        db = _make_db_manager(tmp_path)

        agent = _make_agent(redis_client, hl_config, cfg, db)
        assert agent._get_cycle_interval_sec() == 30.0


# ---------------------------------------------------------------------------
# WI-2 — decouple active-set cadence from journal weight-tilt
# ---------------------------------------------------------------------------

def _seed_regime(redis_ops, symbol: str, regime: str) -> None:
    redis_ops.string_set(regime_current(symbol), json.dumps({
        "regime": regime,
        "adx": 28.0, "atr_pct": 1.0, "atr_percentile": 0.5,
        "confidence": 0.7, "symbol": symbol,
        "ts_ms": int(time.time() * 1000),
    }))


class TestCadenceDecouple:
    def test_regime_change_republishes_within_one_fast_tick(self, tmp_path):
        redis_client = _make_redis_client()
        redis_ops = RedisOperations(redis_client)
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)
        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=True), db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=True):
            with patch("agents.hl_allocator_agent.journal_repo") as mock_journal:
                mock_journal.get_expectancy_by_setup.return_value = []
                # First slow tick at t=1000: regime TRENDING.
                _seed_regime(redis_ops, "BTC", "TRENDING")
                with patch("agents.hl_allocator_agent.time.time", return_value=1000.0):
                    agent.run_cycle()
                raw1 = redis_ops.string_get(hl_allocator_config())
                cfg1 = AllocationConfig.from_json(raw1)
                assert cfg1.is_active("hl_mean_reversion", symbol="BTC") is False

                # Regime FLIPS to RANGE before the 300s slow interval elapses.
                _seed_regime(redis_ops, "BTC", "RANGE")
                # Next FAST tick a few seconds later (well under 300s).
                with patch("agents.hl_allocator_agent.time.time", return_value=1010.0):
                    agent.run_cycle()
                raw2 = redis_ops.string_get(hl_allocator_config())
                cfg2 = AllocationConfig.from_json(raw2)
                # Active set was re-evaluated on the regime label change.
                assert cfg2.is_active("hl_mean_reversion", symbol="BTC") is True
                assert cfg2.is_active("hl_v_reversal", symbol="BTC") is False

    def test_journal_not_reread_until_slow_interval_elapses(self, tmp_path):
        redis_client = _make_redis_client()
        redis_ops = RedisOperations(redis_client)
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)
        cfg = _base_risk_config(enabled=True)
        cfg["allocator_interval_sec"] = 300.0
        cfg["allocator_regime_poll_sec"] = 60.0
        agent = _make_agent(redis_client, hl_config, cfg, db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=True):
            with patch("agents.hl_allocator_agent.journal_repo") as mock_journal:
                mock_journal.get_expectancy_by_setup.return_value = []
                _seed_regime(redis_ops, "BTC", "TRENDING")
                # First tick — slow tilt runs once (journal read).
                with patch("agents.hl_allocator_agent.time.time", return_value=1000.0):
                    agent.run_cycle()
                assert mock_journal.get_expectancy_by_setup.call_count == 1

                # Regime flips → fast active-set republish, but journal MUST NOT
                # be re-read (slow interval not elapsed).
                _seed_regime(redis_ops, "BTC", "RANGE")
                with patch("agents.hl_allocator_agent.time.time", return_value=1010.0):
                    agent.run_cycle()
                assert mock_journal.get_expectancy_by_setup.call_count == 1

                # No regime change, still under 300s → no republish, no journal read.
                with patch("agents.hl_allocator_agent.time.time", return_value=1100.0):
                    agent.run_cycle()
                assert mock_journal.get_expectancy_by_setup.call_count == 1

                # Slow interval elapses (>= 300s since last tilt) → journal re-read.
                with patch("agents.hl_allocator_agent.time.time", return_value=1301.0):
                    agent.run_cycle()
                assert mock_journal.get_expectancy_by_setup.call_count == 2

    def test_no_regime_change_no_republish_between_slow_ticks(self, tmp_path):
        redis_client = _make_redis_client()
        redis_ops = RedisOperations(redis_client)
        hl_config = _make_hl_config(["BTC"])
        db = _make_db_manager(tmp_path)
        agent = _make_agent(redis_client, hl_config, _base_risk_config(enabled=True), db)

        with patch("agents.hl_allocator_agent.is_data_fresh", return_value=True):
            with patch("agents.hl_allocator_agent.journal_repo") as mock_journal:
                mock_journal.get_expectancy_by_setup.return_value = []
                _seed_regime(redis_ops, "BTC", "TRENDING")
                with patch("agents.hl_allocator_agent.time.time", return_value=1000.0):
                    agent.run_cycle()
                raw1 = redis_ops.string_get(hl_allocator_config())

                # Same regime, fast tick — config must be byte-identical (no rewrite
                # of allocator_id) since nothing changed.
                with patch("agents.hl_allocator_agent.time.time", return_value=1010.0):
                    agent.run_cycle()
                raw2 = redis_ops.string_get(hl_allocator_config())
                assert raw1 == raw2
