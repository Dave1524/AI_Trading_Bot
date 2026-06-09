"""Unit tests for HL fills SQLite persistence (hl-fills-sqlite-persistence brief)."""
from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from storage import hl_fills_repo
from storage.database import DatabaseManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mem_db() -> DatabaseManager:
    """In-memory DatabaseManager with hl_fills table initialized."""
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize(db)
    return db


def _make_fill(
    trade_id: str = "trade_001",
    symbol: str = "BTC",
    side: str = "LONG",
    filled_ts: float | None = None,
    setup_id: str = "trend_continuation",
) -> dict:
    return {
        "trade_id": trade_id,
        "symbol": symbol,
        "side": side,
        "size": "0.1",
        "fill_px": "50000.0",
        "slippage_bps": "5.0",
        "setup_id": setup_id,
        "confidence": "0.7",
        "exchange_ts": str(int(time.time() * 1000)),
        "filled_ts": str(filled_ts if filled_ts is not None else time.time()),
        "capital_usd": "10000.0",
    }


_DEFAULT_RISK_CONFIG = {
    "daily_loss_cap_pct": 0.03,
    "max_position_pct": 0.05,
    "max_total_exposure_pct": 0.20,
    "cooldown_sec": 300,
    "max_consecutive_rejects": 5,
    "max_slippage_breaches_in_window": 3,
    "slippage_window": 10,
    "max_ws_disconnects_in_window": 3,
    "ws_disconnect_window_sec": 60,
}


# ---------------------------------------------------------------------------
# Table initialization
# ---------------------------------------------------------------------------


def test_initialize_creates_table() -> None:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize(db)
    cursor = db.execute("PRAGMA table_info(hl_fills)")
    cols = {row[1] for row in cursor.fetchall()}
    assert "id" in cols
    assert "trade_id" in cols
    assert "ts" in cols
    assert "symbol" in cols
    assert "side" in cols
    assert "size" in cols
    assert "fill_px" in cols
    assert "slippage_bps" in cols
    assert "setup_id" in cols
    assert "confidence" in cols
    assert "exchange_ts" in cols
    assert "capital_usd" in cols
    assert "pnl_usd" in cols
    assert "created_at" in cols
    assert "pre_trade_context" in cols
    assert "pre_trade_score" in cols
    assert "pre_trade_blocked" in cols
    assert "pre_trade_block_reason" in cols


def test_initialize_is_idempotent() -> None:
    """Calling initialize() twice must not raise."""
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize(db)
    hl_fills_repo.initialize(db)  # should not raise


# ---------------------------------------------------------------------------
# Insert and get
# ---------------------------------------------------------------------------


def test_insert_and_get(mem_db: DatabaseManager) -> None:
    fill = _make_fill()
    hl_fills_repo.insert_hl_fill(mem_db, fill)
    mem_db.commit()

    rows = hl_fills_repo.get_hl_fills(mem_db)
    assert len(rows) == 1
    row = rows[0]
    assert row["trade_id"] == fill["trade_id"]
    assert row["symbol"] == fill["symbol"]
    assert row["side"] == fill["side"]
    assert row["fill_px"] == pytest.approx(50000.0)
    assert row["slippage_bps"] == pytest.approx(5.0)
    assert row["setup_id"] == fill["setup_id"]
    assert row["confidence"] == pytest.approx(0.7)
    assert row["capital_usd"] == pytest.approx(10000.0)
    assert row["pnl_usd"] is None  # NULL at insert time


def test_insert_idempotent(mem_db: DatabaseManager) -> None:
    """INSERT OR IGNORE — same trade_id results in exactly one row."""
    fill = _make_fill()
    hl_fills_repo.insert_hl_fill(mem_db, fill)
    hl_fills_repo.insert_hl_fill(mem_db, fill)
    mem_db.commit()

    rows = hl_fills_repo.get_hl_fills(mem_db)
    assert len(rows) == 1


def test_clear_all_hl_fills(mem_db: DatabaseManager) -> None:
    hl_fills_repo.insert_hl_fill(mem_db, _make_fill(trade_id="a"))
    hl_fills_repo.insert_hl_fill(mem_db, _make_fill(trade_id="b"))
    mem_db.commit()
    n = hl_fills_repo.clear_all_hl_fills(mem_db)
    assert n == 2
    assert hl_fills_repo.get_hl_fills(mem_db) == []


def test_insert_with_pre_trade_fields(mem_db: DatabaseManager) -> None:
    """Pre-trade framework fields are persisted when provided."""
    fill = _make_fill(trade_id="pt_001")
    fill["pre_trade_context"] = '{"narrative":"unknown","bias":"bullish","setup_type":"hl_trend"}'
    fill["pre_trade_score"] = 0.44
    fill["pre_trade_blocked"] = 0
    fill["pre_trade_block_reason"] = ""

    hl_fills_repo.insert_hl_fill(mem_db, fill)
    mem_db.commit()

    rows = hl_fills_repo.get_hl_fills(mem_db)
    assert len(rows) == 1
    assert "hl_trend" in (rows[0].get("pre_trade_context") or "")
    assert rows[0].get("pre_trade_score") == pytest.approx(0.44)
    assert rows[0].get("pre_trade_blocked") == 0


# ---------------------------------------------------------------------------
# since_ts filter
# ---------------------------------------------------------------------------


def test_get_since_ts_filter(mem_db: DatabaseManager) -> None:
    now = time.time()
    old_ts = now - 200.0   # 200 s ago
    new_ts = now           # now

    hl_fills_repo.insert_hl_fill(mem_db, _make_fill(trade_id="old", filled_ts=old_ts))
    hl_fills_repo.insert_hl_fill(mem_db, _make_fill(trade_id="new", filled_ts=new_ts))
    mem_db.commit()

    # cutoff at 100 s ago (ms) — only "new" should pass
    cutoff_ms = int((now - 100.0) * 1000)
    rows = hl_fills_repo.get_hl_fills(mem_db, since_ts=cutoff_ms)
    assert len(rows) == 1
    assert rows[0]["trade_id"] == "new"


# ---------------------------------------------------------------------------
# limit
# ---------------------------------------------------------------------------


def test_get_limit(mem_db: DatabaseManager) -> None:
    for i in range(5):
        hl_fills_repo.insert_hl_fill(mem_db, _make_fill(trade_id=f"trade_{i:03d}"))
    mem_db.commit()

    rows = hl_fills_repo.get_hl_fills(mem_db, limit=2)
    assert len(rows) == 2


# ---------------------------------------------------------------------------
# by_symbol grouping
# ---------------------------------------------------------------------------


def test_by_symbol_grouping(mem_db: DatabaseManager) -> None:
    for i in range(3):
        hl_fills_repo.insert_hl_fill(mem_db, _make_fill(trade_id=f"btc_{i}", symbol="BTC"))
    for i in range(2):
        hl_fills_repo.insert_hl_fill(mem_db, _make_fill(trade_id=f"eth_{i}", symbol="ETH"))
    mem_db.commit()

    rows = hl_fills_repo.get_hl_fills_by_symbol(mem_db)
    symbols = {r["symbol"] for r in rows}
    assert symbols == {"BTC", "ETH"}

    btc_row = next(r for r in rows if r["symbol"] == "BTC")
    assert btc_row["fills"] == 3


# ---------------------------------------------------------------------------
# by_setup grouping
# ---------------------------------------------------------------------------


def test_by_setup_grouping(mem_db: DatabaseManager) -> None:
    for i in range(2):
        hl_fills_repo.insert_hl_fill(
            mem_db, _make_fill(trade_id=f"trend_{i}", setup_id="trend_continuation")
        )
    for i in range(3):
        hl_fills_repo.insert_hl_fill(
            mem_db, _make_fill(trade_id=f"mean_{i}", setup_id="mean_reversion")
        )
    mem_db.commit()

    rows = hl_fills_repo.get_hl_fills_by_setup(mem_db)
    setups = {r["setup_id"] for r in rows}
    assert setups == {"trend_continuation", "mean_reversion"}

    mr_row = next(r for r in rows if r["setup_id"] == "mean_reversion")
    assert mr_row["fills"] == 3


# ---------------------------------------------------------------------------
# Performance summary structure
# ---------------------------------------------------------------------------


def test_performance_summary_structure(mem_db: DatabaseManager) -> None:
    summary = hl_fills_repo.get_hl_performance_summary(mem_db)
    assert "total_fills" in summary
    assert "avg_slippage_bps" in summary
    assert "total_pnl_usd" in summary
    assert "by_symbol" in summary
    assert "by_setup" in summary
    # Empty table → zero fills
    assert summary["total_fills"] == 0


# ---------------------------------------------------------------------------
# OMS integration: writes to SQLite
# ---------------------------------------------------------------------------


def test_oms_writes_to_sqlite(mem_db: DatabaseManager, redis_ops) -> None:
    """OMS constructed with db= must persist fills to hl_fills."""
    from domain.types import Side
    from execution.oms import OrderManagementSystem
    from execution.paper_sim import PaperSim
    from risk.hl_circuit_breakers import HLCircuitBreaker
    from risk.hl_kill_switch import HLKillSwitch
    from risk.hl_limits import HLRiskLimits
    from strategy.base import Signal

    paper_sim = MagicMock(spec=PaperSim)
    paper_result = MagicMock()
    paper_result.filled = True
    paper_result.filled_size = 0.1
    paper_result.avg_px = 50000.0
    paper_result.slippage_bps = 5.0
    paper_result.reject_reason = None
    paper_sim.fill.return_value = paper_result

    oms = OrderManagementSystem(
        paper_sim=paper_sim,
        risk_limits=HLRiskLimits(_DEFAULT_RISK_CONFIG),
        kill_switch=HLKillSwitch(redis_ops),
        circuit_breaker=HLCircuitBreaker(redis_ops, _DEFAULT_RISK_CONFIG),
        redis_ops=redis_ops,
        capital_usd=10_000.0,
        db=mem_db,
    )

    # size_usd = 0.001 * 50005 = ~50 < max_position_pct (5% of 10k = 500)
    signal = Signal(
        symbol="BTC",
        side=Side.LONG,
        size=0.001,
        confidence=0.7,
        setup_id="trend_continuation",
        exchange_ts=int(time.time() * 1000),
    )
    l2 = {"bids": [[50000.0, 1.0]], "asks": [[50010.0, 1.0]]}

    result = oms.submit(signal, l2_snapshot=l2, oracle_px=50005.0)
    assert result.filled

    rows = hl_fills_repo.get_hl_fills(mem_db)
    assert len(rows) == 1
    assert rows[0]["symbol"] == "BTC"
    assert rows[0]["side"] == "LONG"


def test_oms_gate0_blocks_incomplete_context(redis_ops) -> None:
    """SPEC-009 S8.2 Gate 0: an injected blocking validator rejects a stop_loss=0 context."""
    from domain.types import Side
    from execution.oms import OrderManagementSystem
    from execution.paper_sim import PaperSim
    from pre_trade import PreTradeContextValidator, build_context_from_signal
    from risk.hl_circuit_breakers import HLCircuitBreaker
    from risk.hl_kill_switch import HLKillSwitch
    from risk.hl_limits import HLRiskLimits
    from strategy.base import Signal

    oms = OrderManagementSystem(
        paper_sim=PaperSim(),
        risk_limits=HLRiskLimits(_DEFAULT_RISK_CONFIG),
        kill_switch=HLKillSwitch(redis_ops),
        circuit_breaker=HLCircuitBreaker(redis_ops, _DEFAULT_RISK_CONFIG),
        redis_ops=redis_ops,
        capital_usd=10_000.0,
        pre_trade_validator=PreTradeContextValidator(min_completeness_fields=5, blocking=True),
    )
    signal = Signal(symbol="BTC", side=Side.LONG, size=0.001, confidence=0.7,
                    setup_id="s1", exchange_ts=1)
    # No StopPlan → stop_loss=0 → 3/9 fields → Gate 0 rejects before any fill.
    ctx = build_context_from_signal("BTC", "s1", "LONG", 0.7, 1, {"mark_px": 50_000.0})
    l2 = {"bids": [[50000.0, 1.0]], "asks": [[50010.0, 1.0]]}
    result = oms.submit(signal, l2_snapshot=l2, oracle_px=50005.0, pre_trade_context=ctx)
    assert result.filled is False
    assert result.reject_reason and result.reject_reason.startswith("pre_trade_incomplete")


def test_insert_persists_stop_columns(mem_db: DatabaseManager) -> None:
    """SPEC-009 Story 06 — stop/target/lifecycle columns round-trip through hl_fills."""
    fill = {
        "trade_id": "t-stop", "symbol": "BTC", "side": "LONG", "size": "0.01",
        "fill_px": "50000", "slippage_bps": "1.0", "setup_id": "s1",
        "confidence": "0.7", "exchange_ts": "1", "filled_ts": str(time.time()),
        "capital_usd": "10000",
        "stop_loss_px": "49850", "target_px": "50300", "stop_order_id": "paper_stop_x",
        "lifecycle_state": "ACTIVE", "stop_verified_ts": "123.0", "flatten_reason": "",
    }
    hl_fills_repo.insert_hl_fill(mem_db, fill)
    mem_db.commit()
    rows = hl_fills_repo.get_hl_fills(mem_db)
    assert rows[0]["stop_loss_px"] == 49850.0
    assert rows[0]["stop_order_id"] == "paper_stop_x"
    assert rows[0]["lifecycle_state"] == "ACTIVE"


# ---------------------------------------------------------------------------
# OMS integration: SQLite error must not crash submit()
# ---------------------------------------------------------------------------


def test_oms_sqlite_error_doesnt_crash(redis_ops) -> None:
    """A broken DB must not prevent OMS from returning a FillResult."""
    from domain.types import Side
    from execution.oms import FillResult, OrderManagementSystem
    from execution.paper_sim import PaperSim
    from risk.hl_circuit_breakers import HLCircuitBreaker
    from risk.hl_kill_switch import HLKillSwitch
    from risk.hl_limits import HLRiskLimits
    from strategy.base import Signal

    paper_sim = MagicMock(spec=PaperSim)
    paper_result = MagicMock()
    paper_result.filled = True
    paper_result.filled_size = 0.1
    paper_result.avg_px = 50000.0
    paper_result.slippage_bps = 5.0
    paper_result.reject_reason = None
    paper_sim.fill.return_value = paper_result

    # Broken DB — every call raises
    broken_db = MagicMock(spec=DatabaseManager)
    broken_db.execute.side_effect = Exception("disk is full")
    broken_db.commit.side_effect = Exception("disk is full")

    oms = OrderManagementSystem(
        paper_sim=paper_sim,
        risk_limits=HLRiskLimits(_DEFAULT_RISK_CONFIG),
        kill_switch=HLKillSwitch(redis_ops),
        circuit_breaker=HLCircuitBreaker(redis_ops, _DEFAULT_RISK_CONFIG),
        redis_ops=redis_ops,
        capital_usd=10_000.0,
        db=broken_db,
    )

    # size_usd = 0.001 * 50005 = ~50 < max_position_pct (5% of 10k = 500)
    signal = Signal(
        symbol="BTC",
        side=Side.LONG,
        size=0.001,
        confidence=0.7,
        setup_id="trend_continuation",
        exchange_ts=int(time.time() * 1000),
    )
    l2 = {"bids": [[50000.0, 1.0]], "asks": [[50010.0, 1.0]]}

    result = oms.submit(signal, l2_snapshot=l2, oracle_px=50005.0)
    # fill must succeed — SQLite failure is swallowed
    assert isinstance(result, FillResult)
    assert result.filled
