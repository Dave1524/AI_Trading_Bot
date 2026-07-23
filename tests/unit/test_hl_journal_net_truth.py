"""A2 — journal writes net-of-fee truth (Notion story 252, Net-Edge Reset Phase A).

The live trade journal (hl_trade_journal) previously left fee_usd / net_pnl_usd /
net_realized_R NULL — every downstream net surface (allocator, dashboard, EOD)
read a gross number that doesn't pay bills. A2 populates them at close by reusing
A1's honest ``_paper_close_accounting`` (the single cost owner), and flags
``accounting_source`` so estimated and measured never mix silently.

Acceptance criteria proven here:
  AC1  100% of new LIVE closes carry non-null fee_usd / net_pnl_usd / net_realized_R.
  AC2  net_realized_R == net_pnl_usd/(r_unit*size) == realized_R − cost_in_R.
  AC3  fee is the WHOLE-trade sum across every ladder leg, not entry+final only.
  AC4  estimated flag set; shadow (counterfactual) rows stay gross-only.
"""

from __future__ import annotations

import inspect
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent
from config.loader import load_config
from config.schema import RedisConfig
from domain.types import Side
from exits.target_planner import HONEST_SLIPPAGE_BPS_PER_LEG, TAKER_FEE_BPS_PER_LEG
from exits.trade_journal import ClosedTrade
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_trade_log
from redis_layer.operations import RedisOperations
from storage import hl_fills_repo, journal_repo
from storage.database import DatabaseManager
from venues.hyperliquid.config import HLConfig


def _redis() -> RedisClient:
    import fakeredis

    server = fakeredis.FakeServer()
    client = RedisClient(RedisConfig())
    client._client = fakeredis.FakeRedis(server=server, decode_responses=True)
    client._connected = True
    return client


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
    return {"risk_pct": 0.01, "k_atr": 2.0}


def _feat(spread_bps: float | None = None) -> dict:
    f = {"updated_ts_ms": 1_000_000, "mark_px": 50_000.0, "oracle_px": 50_000.0, "atr_1m": 100.0}
    if spread_bps is not None:
        f["spread_bps"] = spread_bps
    return f


@pytest.fixture
def agent() -> HLExecutorAgent:
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize(db)
    client = _redis()
    a = HLExecutorAgent(
        load_config(), _hl_config(), client, _risk_config(), capital_usd=10_000.0, db=db
    )
    a._initialize()
    return a


def _seed_open(
    agent: HLExecutorAgent,
    *,
    trade_id: str = "t1",
    symbol: str = "BTC",
    side: Side = Side.LONG,
    entry_px: float = 50_000.0,
    size: float = 0.01,
    r_unit: float = 250.0,
    slippage_bps: float = HONEST_SLIPPAGE_BPS_PER_LEG,
    spread_bps: float | None = None,
    setup_id: str = "s1",
) -> None:
    """Mirror what _write_trade_log persists at entry, then open the journal entry."""
    ops = RedisOperations(agent.redis_client)
    entry_fee = agent._paper_fee_usd(size, entry_px, "entry")
    ops.hash_set(
        hl_trade_log(trade_id),
        {
            "symbol": symbol,
            "side": side.value,
            "size": str(size),
            "fill_px": str(entry_px),
            "fee_usd": str(entry_fee),
            "slippage_bps": str(slippage_bps),
            "filled_ts": "1000000",
        },
    )
    ops.string_set(hl_features(symbol), json.dumps(_feat(spread_bps)), ttl=None)
    agent._journal.open(
        trade_id, symbol, side, entry_px=entry_px, entry_ts_ms=0,
        capital_usd=agent._capital_usd, r_unit=r_unit, setup_id=setup_id,
    )
    agent._open_trade_ids[symbol] = trade_id


def _expected_net(
    *, side: Side, entry_px: float, exit_px: float, size: float,
    entry_slip_bps: float, exit_slip_bps: float,
) -> tuple[float, float]:
    """Independently compute (gross, net) at the honest owner rates."""
    sign = 1.0 if side == Side.LONG else -1.0
    gross = (exit_px - entry_px) * size * sign
    fee = TAKER_FEE_BPS_PER_LEG / 10_000.0 * size * (entry_px + exit_px)
    slip = size * (entry_px * entry_slip_bps + exit_px * exit_slip_bps) / 10_000.0
    return gross, gross - fee - slip


# ── AC: dataclass surface ───────────────────────────────────────────────────
def test_closed_trade_new_fields_default_none():
    ct = ClosedTrade(
        trade_id="t", symbol="BTC", side="LONG", entry_px=1.0, exit_px=1.0,
        entry_ts_ms=0, exit_ts_ms=1, time_in_trade_sec=1.0, capital_usd=1.0,
        risk_pct=0.01, r_unit=1.0, realized_R=0.0, mae_R=0.0, mfe_R=0.0,
        exit_reason="x", regime=None, setup_id=None,
    )
    assert ct.fee_usd is None
    assert ct.funding_usd is None
    assert ct.accounting_source is None


def test_insert_roundtrips_net_columns():
    db = DatabaseManager(":memory:")
    hl_fills_repo.initialize_journal(db)
    ct = ClosedTrade(
        trade_id="t9", symbol="BTC", side="LONG", entry_px=50_000.0, exit_px=51_000.0,
        entry_ts_ms=0, exit_ts_ms=1, time_in_trade_sec=5.0, capital_usd=10_000.0,
        risk_pct=0.01, r_unit=250.0, realized_R=4.0, mae_R=-0.5, mfe_R=4.2,
        exit_reason="target_hit", regime="TRENDING", setup_id="s1",
        fee_usd=2.51, funding_usd=0.0, net_pnl_usd=4.99, net_realized_R=1.996,
        accounting_source="estimated",
    )
    journal_repo.insert_journal_entry(db, ct)
    db.commit()
    row = journal_repo.get_journal_entries(db)[0]
    assert row["fee_usd"] == pytest.approx(2.51)
    assert row["funding_usd"] == pytest.approx(0.0)
    assert row["net_pnl_usd"] == pytest.approx(4.99)
    assert row["net_realized_R"] == pytest.approx(1.996)
    assert row["accounting_source"] == "estimated"


def test_migration_adds_columns_to_legacy_table():
    db = DatabaseManager(":memory:")
    # A legacy journal table that already has variant but not the A2 columns.
    db.execute(
        """
        CREATE TABLE hl_trade_journal (
            id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id TEXT NOT NULL,
            symbol TEXT NOT NULL, side TEXT NOT NULL, entry_px REAL NOT NULL,
            exit_px REAL NOT NULL, entry_ts_ms INTEGER NOT NULL, exit_ts_ms INTEGER NOT NULL,
            time_in_trade_sec REAL NOT NULL, capital_usd REAL NOT NULL, risk_pct REAL NOT NULL,
            r_unit REAL NOT NULL, realized_R REAL NOT NULL, mae_R REAL NOT NULL,
            mfe_R REAL NOT NULL, exit_reason TEXT NOT NULL, regime TEXT, setup_id TEXT,
            variant TEXT NOT NULL DEFAULT 'live', created_at REAL NOT NULL,
            UNIQUE(trade_id, variant)
        );
        """
    )
    db.commit()
    hl_fills_repo.initialize_journal(db)  # runs migrations idempotently
    cols = {r[1] for r in db.execute("PRAGMA table_info(hl_trade_journal)").fetchall()}
    assert {"fee_usd", "funding_usd", "accounting_source"} <= cols


# ── AC1 + AC4: live close populates net + estimated flag ─────────────────────
@pytest.mark.parametrize("side", [Side.LONG, Side.SHORT])
def test_close_populates_net_fields(agent, side):
    _seed_open(agent, side=side)
    agent._close_journal_entry("BTC", exit_px=50_500.0, exit_reason="target_hit")
    row = journal_repo.get_journal_entries(agent._db)[0]
    assert row["fee_usd"] is not None and row["fee_usd"] > 0.0
    assert row["net_pnl_usd"] is not None
    assert row["net_realized_R"] is not None
    assert row["accounting_source"] == "estimated"


# ── AC2: the net_R identity ─────────────────────────────────────────────────
@pytest.mark.parametrize(
    "side,entry_px,exit_px,reason",
    [
        (Side.LONG, 50_000.0, 50_500.0, "target_hit"),
        (Side.LONG, 50_000.0, 49_750.0, "stop_hit"),
        (Side.SHORT, 50_000.0, 49_600.0, "target_hit"),
        (Side.SHORT, 50_000.0, 50_250.0, "reversal_signal"),
    ],
)
def test_net_R_identity(agent, side, entry_px, exit_px, reason):
    size, r_unit = 0.01, 250.0
    _seed_open(agent, side=side, entry_px=entry_px, size=size, r_unit=r_unit)
    agent._close_journal_entry("BTC", exit_px=exit_px, exit_reason=reason)
    row = journal_repo.get_journal_entries(agent._db)[0]

    gross, net = _expected_net(
        side=side, entry_px=entry_px, exit_px=exit_px, size=size,
        entry_slip_bps=HONEST_SLIPPAGE_BPS_PER_LEG, exit_slip_bps=HONEST_SLIPPAGE_BPS_PER_LEG,
    )
    denom = r_unit * size
    assert row["net_pnl_usd"] == pytest.approx(net)
    assert row["net_realized_R"] == pytest.approx(net / denom)
    # net_R == gross_R − cost_in_R
    cost_in_R = (gross - net) / denom
    assert row["net_realized_R"] == pytest.approx(row["realized_R"] - cost_in_R)


# ── AC3: fee is the whole-trade sum across ALL ladder legs ───────────────────
def test_three_leg_ladder_fee_is_full_sum(agent):
    # A scaled-out trade: entry, TP1 (40%), TP2 (40%), runner (20%). The journal
    # closes at the volume-weighted exit; because a constant per-leg bps is linear
    # in notional, the whole-trade fee must equal Σ per-leg fees — never entry+final.
    size, entry_px = 0.01, 50_000.0
    legs = [(0.4 * size, 50_400.0), (0.4 * size, 50_800.0), (0.2 * size, 51_200.0)]
    exit_notional = sum(sz * px for sz, px in legs)
    vwap = exit_notional / size
    _seed_open(agent, side=Side.LONG, entry_px=entry_px, size=size)

    agent._close_journal_entry("BTC", exit_px=vwap, exit_reason="target_hit", n_exits=3)
    row = journal_repo.get_journal_entries(agent._db)[0]

    bps = TAKER_FEE_BPS_PER_LEG / 10_000.0
    entry_fee = bps * size * entry_px
    per_leg_exit_fee = sum(bps * sz * px for sz, px in legs)
    assert row["fee_usd"] == pytest.approx(entry_fee + per_leg_exit_fee)
    assert row["n_exits"] == 3


# ── AC4: shadow (counterfactual) rows must stay gross-only ───────────────────
def test_shadow_persistence_stays_gross_only():
    # The shadow-trail arm is a counterfactual; it must never carry net accounting.
    src = inspect.getsource(HLExecutorAgent._record_shadow_outcome)
    assert "net_pnl_usd" not in src
    assert "net_realized_R" not in src
    assert "_journal_net_fields" not in src
