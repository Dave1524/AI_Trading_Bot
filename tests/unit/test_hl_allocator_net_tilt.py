"""A3 — allocator steers on NET-of-fee R, not gross (Net-Edge Reset, story 253).

The one actively-harmful defect: a gross-positive but net-negative strategy was
up-weighted by the allocator. A3 feeds `net_realized_R` into the expectancy tilt
so such a strategy tilts < 1.0, while a genuinely net-positive one tilts >= 1.0.

TDD: written before the journal_repo / hl_allocator_agent changes.
Gate: make test-hl + make lint.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import fakeredis
import pytest

from agents.hl_allocator_agent import HLAllocatorAgent
from allocator.deterministic import _tilt_weight
from exits.trade_journal import ClosedTrade
from redis_layer.client import RedisClient
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _journal_db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    return db


def _closed(
    trade_id: str,
    *,
    setup_id: str,
    realized_R: float,
    net_realized_R: float | None,
    time_in_trade_sec: float = 60.0,
) -> ClosedTrade:
    """A live closed trade with independent gross vs net R (net carries the fee toll)."""
    return ClosedTrade(
        trade_id=trade_id,
        symbol="BTC",
        side="LONG",
        entry_px=50_000.0,
        exit_px=51_000.0,
        entry_ts_ms=0,
        exit_ts_ms=1_000,
        time_in_trade_sec=time_in_trade_sec,
        capital_usd=10_000.0,
        risk_pct=0.01,
        r_unit=500.0,
        realized_R=realized_R,
        net_realized_R=net_realized_R,
        mae_R=-0.5,
        mfe_R=1.5,
        exit_reason="target_hit",
        regime="TRENDING",
        setup_id=setup_id,
        variant="live",
    )


def _seed(db: DatabaseManager, setup_id: str, n: int, realized_R: float, net_realized_R: float | None) -> None:
    for i in range(n):
        journal_repo.insert_journal_entry(
            db, _closed(f"{setup_id}-{i}", setup_id=setup_id, realized_R=realized_R, net_realized_R=net_realized_R)
        )
    db.commit()


def _make_agent(db: DatabaseManager) -> HLAllocatorAgent:
    fake = fakeredis.FakeRedis(decode_responses=True)
    redis_client = MagicMock(spec=RedisClient)
    redis_client.client = fake
    global_cfg = MagicMock()
    global_cfg.system.heartbeat_interval_sec = 1
    global_cfg.system.heartbeat_ttl_sec = 5
    global_cfg.system.redis_reconnect_base_delay_sec = 0.1
    global_cfg.system.redis_reconnect_max_delay_sec = 1.0
    hl_config = MagicMock()
    hl_config.symbols = ["BTC"]
    return HLAllocatorAgent(
        config=global_cfg,
        hl_config=hl_config,
        redis_client=redis_client,
        risk_config={"allocator_enabled": True},
        db=db,
    )


_MIN_SAMPLE = 10  # allocator_min_sample default


# ---------------------------------------------------------------------------
# journal_repo: net column is exposed alongside gross (additive)
# ---------------------------------------------------------------------------

def test_expectancy_by_setup_returns_avg_net_realized_R() -> None:
    db = _journal_db()
    # gross +1.0 but net -0.3 (the fee toll flips the sign)
    _seed(db, "hl_trend_continuation", n=3, realized_R=1.0, net_realized_R=-0.3)

    row = next(r for r in journal_repo.get_expectancy_by_setup(db) if r["setup_id"] == "hl_trend_continuation")

    assert row["avg_realized_R"] == pytest.approx(1.0)  # gross unchanged for attribution callers
    assert row["avg_net_realized_R"] == pytest.approx(-0.3)


def test_expectancy_by_setup_net_none_when_no_net_rows() -> None:
    db = _journal_db()
    _seed(db, "hl_breakout", n=2, realized_R=0.5, net_realized_R=None)  # pre-A2 rows

    row = next(r for r in journal_repo.get_expectancy_by_setup(db) if r["setup_id"] == "hl_breakout")

    assert row["avg_realized_R"] == pytest.approx(0.5)
    assert row["avg_net_realized_R"] is None  # AVG over all-NULL → NULL


# ---------------------------------------------------------------------------
# agent: the tilt input is fed NET, not gross
# ---------------------------------------------------------------------------

def test_read_journal_metrics_feeds_net_R() -> None:
    db = _journal_db()
    _seed(db, "hl_trend_continuation", n=12, realized_R=1.0, net_realized_R=-0.3)

    metrics = _make_agent(db)._read_journal_metrics()

    m = metrics["hl_trend_continuation"]
    assert m["count"] == 12
    # The allocator's tilt reads `avg_realized_R`; A3 puts NET there.
    assert m["avg_realized_R"] == pytest.approx(-0.3)


def test_read_journal_metrics_none_net_coerced_to_zero() -> None:
    db = _journal_db()
    _seed(db, "hl_breakout", n=12, realized_R=0.8, net_realized_R=None)

    m = _make_agent(db)._read_journal_metrics()["hl_breakout"]

    assert m["avg_realized_R"] == 0.0  # no net data → neutral, never the +0.8 gross boost


# ---------------------------------------------------------------------------
# tilt sign (AC1) — via the fed metrics dict
# ---------------------------------------------------------------------------

def test_gross_positive_net_negative_tilts_below_one() -> None:
    metrics = {"hl_trend_continuation": {"avg_realized_R": -0.3, "count": 12}}
    tilt = _tilt_weight("hl_trend_continuation", metrics, _MIN_SAMPLE, 0.5, 1.5)
    assert tilt < 1.0


def test_net_positive_tilts_at_or_above_one() -> None:
    metrics = {"hl_range_reversion": {"avg_realized_R": 0.4, "count": 12}}
    tilt = _tilt_weight("hl_range_reversion", metrics, _MIN_SAMPLE, 0.5, 1.5)
    assert tilt >= 1.0


def test_none_net_tilts_neutral_never_boosted() -> None:
    # None coerced to 0.0 by the agent → neutral 1.0 multiplier, never > 1.0.
    metrics = {"hl_breakout": {"avg_realized_R": 0.0, "count": 12}}
    tilt = _tilt_weight("hl_breakout", metrics, _MIN_SAMPLE, 0.5, 1.5)
    assert tilt == pytest.approx(1.0)


def test_cold_start_below_min_sample_unchanged() -> None:
    # count < min_sample → neutral, regardless of net sign (AC4).
    metrics = {"hl_trend_continuation": {"avg_realized_R": -0.3, "count": 3}}
    tilt = _tilt_weight("hl_trend_continuation", metrics, _MIN_SAMPLE, 0.5, 1.5)
    assert tilt == pytest.approx(1.0)
