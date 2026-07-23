"""A2 — one-off backfill that restates historical live journal rows at the honest
net rate, flagged estimated (Notion story 252).

The 570 historical hl_trade_journal rows predate A1/A2 and carry NULL net columns.
This restates them so the allocator/EOD/dashboard have a net series to read, and
tags accounting_source='estimated' so a query can always separate measured from
estimated.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from exits.target_planner import HONEST_SLIPPAGE_BPS_PER_LEG, TAKER_FEE_BPS_PER_LEG
from exits.trade_journal import ClosedTrade
from scripts.backfill_hl_journal_net import backfill_journal_net
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager


def _db() -> DatabaseManager:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize(db)
    return db


def _insert_history(
    db: DatabaseManager,
    *,
    trade_id: str = "h1",
    side: str = "LONG",
    entry_px: float = 50_000.0,
    exit_px: float = 50_500.0,
    size: float = 0.01,
    r_unit: float = 250.0,
    variant: str = "live",
) -> None:
    """A pre-A2 closed trade: journal row with NULL net + its entry fill (size)."""
    sign = 1.0 if side == "LONG" else -1.0
    ct = ClosedTrade(
        trade_id=trade_id, symbol="BTC", side=side, entry_px=entry_px, exit_px=exit_px,
        entry_ts_ms=0, exit_ts_ms=1_000, time_in_trade_sec=5.0, capital_usd=10_000.0,
        risk_pct=0.01, r_unit=r_unit, realized_R=(exit_px - entry_px) * sign / r_unit,
        mae_R=-0.5, mfe_R=1.0, exit_reason="target_hit", regime="TRENDING",
        setup_id="s1", variant=variant,
    )
    journal_repo.insert_journal_entry(db, ct)
    hl_fills_repo.insert_hl_fill(
        db,
        {
            "trade_id": trade_id, "symbol": "BTC", "side": side, "size": str(size),
            "fill_px": str(entry_px), "slippage_bps": "0", "setup_id": "s1",
            "confidence": "0.6", "exchange_ts": "0", "filled_ts": "0",
            "capital_usd": "10000",
        },
    )
    db.commit()


def _expected_net(*, side, entry_px, exit_px, size, r_unit):
    sign = 1.0 if side == "LONG" else -1.0
    gross = (exit_px - entry_px) * size * sign
    fee = TAKER_FEE_BPS_PER_LEG / 10_000.0 * size * (entry_px + exit_px)
    slip = HONEST_SLIPPAGE_BPS_PER_LEG / 10_000.0 * size * (entry_px + exit_px)
    net = gross - fee - slip
    return fee, net, net / (r_unit * size)


def test_dry_run_scans_but_writes_nothing():
    db = _db()
    _insert_history(db)
    result = backfill_journal_net(db, dry_run=True)
    assert result["scanned"] == 1
    assert result["restated"] == 0
    row = journal_repo.get_journal_entries(db)[0]
    assert row["net_pnl_usd"] is None
    assert row["fee_usd"] is None


def test_restates_null_net_rows_at_honest_rate():
    db = _db()
    _insert_history(db)
    result = backfill_journal_net(db, dry_run=False)
    assert result["restated"] == 1
    row = journal_repo.get_journal_entries(db)[0]
    fee, net, net_R = _expected_net(
        side="LONG", entry_px=50_000.0, exit_px=50_500.0, size=0.01, r_unit=250.0
    )
    assert row["fee_usd"] == pytest.approx(fee)
    assert row["net_pnl_usd"] == pytest.approx(net)
    assert row["net_realized_R"] == pytest.approx(net_R)
    assert row["accounting_source"] == "estimated"


def test_backfill_is_idempotent():
    db = _db()
    _insert_history(db)
    backfill_journal_net(db, dry_run=False)
    second = backfill_journal_net(db, dry_run=False)
    assert second["scanned"] == 0  # already-net rows are not re-scanned
    assert second["restated"] == 0


def test_shadow_rows_are_not_backfilled():
    db = _db()
    _insert_history(db, trade_id="s_shadow", variant="shadow_trail")
    result = backfill_journal_net(db, dry_run=False)
    assert result["scanned"] == 0  # only variant='live' is in scope
    row = journal_repo.get_journal_entries(db)[0]
    assert row["net_pnl_usd"] is None


def test_measured_and_estimated_are_separable():
    db = _db()
    _insert_history(db, trade_id="est1")
    backfill_journal_net(db, dry_run=False)
    # A hypothetical measured row (exchange-sourced) stays distinct.
    db.execute(
        "UPDATE hl_trade_journal SET accounting_source = 'exchange' WHERE trade_id = 'est1'"
    )
    _insert_history(db, trade_id="est2")
    backfill_journal_net(db, dry_run=False)
    est = db.execute(
        "SELECT COUNT(*) FROM hl_trade_journal WHERE accounting_source = 'estimated'"
    ).fetchone()[0]
    exch = db.execute(
        "SELECT COUNT(*) FROM hl_trade_journal WHERE accounting_source = 'exchange'"
    ).fetchone()[0]
    assert est == 1
    assert exch == 1
