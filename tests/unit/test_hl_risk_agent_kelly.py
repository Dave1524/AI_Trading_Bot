"""Unit tests for HLRiskAgent's live Kelly-estimator wiring (hl-kelly-sizing-estimator brief)."""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_risk_agent import HLRiskAgent
from config.schema import GlobalConfig, HyperliquidConfig, RedisConfig
from exits.stop_engine import StopPlan
from exits.trade_journal import ClosedTrade
from redis_layer.client import RedisClient
from redis_layer.operations import RedisOperations
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager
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
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=["BTC"],
    )


def _config(**sizing_overrides: object) -> GlobalConfig:
    sizing = {
        "kelly_min_trades": 5,
        "kelly_estimation_enabled": True,
        "kelly_refresh_interval_sec": 60.0,
    }
    sizing.update(sizing_overrides)
    cfg = GlobalConfig()
    cfg.hyperliquid = HyperliquidConfig(exits={"sizing": sizing})
    return cfg


def _stop_plan() -> StopPlan:
    return StopPlan(
        stop_px=49_000.0,
        stop_distance=1_000.0,
        k_used=2.0,
        basis="atr",
        regime="TRENDING",
        reduce_size_signal=False,
    )


def _agent(config: GlobalConfig, db: DatabaseManager | None) -> HLRiskAgent:
    client, _ = _redis()
    return HLRiskAgent(config, _hl_config(), client, {}, {}, db=db)


def _db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize(db)
    return db


def _mixed_r(i: int) -> float:
    return 1.0 if i % 2 == 0 else -1.0


def _seed_trades(db: DatabaseManager, setup_id: str, n: int) -> None:
    for i in range(n):
        journal_repo.insert_journal_entry(
            db,
            ClosedTrade(
                trade_id=f"{setup_id}-{i}",
                symbol="BTC",
                side="LONG",
                entry_px=50_000.0,
                exit_px=51_000.0,
                entry_ts_ms=0,
                exit_ts_ms=1_000 + i,
                time_in_trade_sec=100.0,
                capital_usd=10_000.0,
                risk_pct=0.01,
                r_unit=500.0,
                realized_R=_mixed_r(i),
                mae_R=-0.5,
                mfe_R=1.5,
                exit_reason="stop_hit",
                regime="TRENDING",
                setup_id=setup_id,
                variant="live",
            ),
        )
    db.commit()


class TestSizingConfigKellyWiring:
    def test_populated_at_or_above_min_trades(self) -> None:
        db = _db()
        _seed_trades(db, "trend_continuation", 5)
        agent = _agent(_config(), db)

        cfg = agent._sizing_config(_stop_plan(), "trend_continuation")

        assert cfg["fractional_kelly_enabled"] is True
        assert cfg["kelly_win_rate"] == pytest.approx(0.6)
        assert cfg["kelly_avg_win_r"] == pytest.approx(1.0)
        assert cfg["kelly_avg_loss_r"] == pytest.approx(1.0)

    def test_unmodified_below_min_trades(self) -> None:
        db = _db()
        _seed_trades(db, "trend_continuation", 4)
        agent = _agent(_config(), db)

        cfg = agent._sizing_config(_stop_plan(), "trend_continuation")

        assert "kelly_win_rate" not in cfg
        assert cfg.get("fractional_kelly_enabled") is not True

    def test_disabled_toggle_stays_unmodified_even_with_ample_history(self) -> None:
        db = _db()
        _seed_trades(db, "trend_continuation", 500)
        agent = _agent(_config(kelly_estimation_enabled=False), db)

        cfg = agent._sizing_config(_stop_plan(), "trend_continuation")

        assert "kelly_win_rate" not in cfg
        assert cfg.get("fractional_kelly_enabled") is not True

    def test_no_db_stays_unmodified(self) -> None:
        agent = _agent(_config(), db=None)

        cfg = agent._sizing_config(_stop_plan(), "trend_continuation")

        assert "kelly_win_rate" not in cfg

    def test_db_error_falls_back_to_unmodified(self) -> None:
        db = _db()
        _seed_trades(db, "trend_continuation", 5)
        agent = _agent(_config(), db)

        with patch(
            "agents.hl_risk_agent.journal_repo.get_recent_realized_r",
            side_effect=RuntimeError("boom"),
        ):
            cfg = agent._sizing_config(_stop_plan(), "trend_continuation")

        assert "kelly_win_rate" not in cfg

    def test_throttle_avoids_repeat_db_read_within_window(self) -> None:
        db = _db()
        _seed_trades(db, "trend_continuation", 5)
        agent = _agent(_config(kelly_refresh_interval_sec=9999.0), db)

        with patch(
            "agents.hl_risk_agent.journal_repo.get_recent_realized_r",
            wraps=journal_repo.get_recent_realized_r,
        ) as spy:
            agent._sizing_config(_stop_plan(), "trend_continuation")
            agent._sizing_config(_stop_plan(), "trend_continuation")

        assert spy.call_count == 1
