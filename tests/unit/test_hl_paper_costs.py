"""A1 — honest paper-fill costs (Notion story 251).

Proves the paper executor charges the same honest cost the backtest harness
already charges: 2.5 bps fee + 3.5 bps slippage per leg = ~12 bps round trip.

Covers all four story-251 acceptance criteria:
  AC1  fee debited at the config rate, one owner (no stray literal).
  AC2  every fill records a non-zero slippage (no more zero-slip mark fills).
  AC3  fee calc correct across leg types (entry, TP1/TP2, stop, runner close).
  AC4  harness and paper engine provably resolve the SAME cost config (parity).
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
from exits.target_planner import (
    HONEST_SLIPPAGE_BPS_PER_LEG,
    TAKER_FEE_BPS_PER_LEG,
)
from redis_layer.client import RedisClient
from redis_layer.keys import hl_features, hl_risk_approved, hl_trade_log
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig

_HONEST_ROUND_TRIP_BPS = 12.0  # 2 legs * (2.5 fee + 3.5 slip); the CLAUDE.md fee floor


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
    }


def _feat(spread_bps: float | None = None) -> dict:
    f = {
        "updated_ts_ms": 1_000_000,
        "mark_px": 50_000.0,
        "oracle_px": 50_000.0,
        "atr_1m": 100.0,
    }
    if spread_bps is not None:
        f["spread_bps"] = spread_bps
    return f


def _approved_payload() -> dict[str, str]:
    from pre_trade import build_context_from_signal

    ctx = build_context_from_signal("BTC", "s1", "LONG", 0.65, 1000, _feat())
    return {
        "symbol": "BTC",
        "side": "LONG",
        "size": "0.01",
        "confidence": "0.65",
        "setup_id": "s1",
        "exchange_ts": "1000",
        "price": "50000",
        "pre_trade_score": "0.55",
        "pre_trade_context": ctx.to_json(),
    }


@pytest.fixture
def agent():
    client, _ = _redis()
    a = HLExecutorAgent(
        load_config(), _hl_config(), client, _risk_config(), capital_usd=10_000.0
    )
    a._initialize()
    return a


# ── AC3: fee calc across all leg types ──────────────────────────────────────
@pytest.mark.parametrize(
    "leg",
    ["entry", "tp1", "tp2", "stop", "runner"],
)
def test_fee_per_leg(agent, leg):
    size, px = 0.01, 50_000.0
    fee = agent._paper_fee_usd(size, px, leg)
    # Every leg is charged the honest taker rate from the single owner.
    expected = abs(size * px) * TAKER_FEE_BPS_PER_LEG / 10_000.0
    assert fee == pytest.approx(expected)
    assert fee > 0.0


# ── AC2: non-zero slippage model ────────────────────────────────────────────
def test_slippage_bps_defaults_to_honest_constant(agent):
    # No live spread available → honest fixed default (never zero).
    assert agent._paper_slippage_bps(_feat()) == pytest.approx(HONEST_SLIPPAGE_BPS_PER_LEG)
    assert agent._paper_slippage_bps({}) == pytest.approx(HONEST_SLIPPAGE_BPS_PER_LEG)
    assert HONEST_SLIPPAGE_BPS_PER_LEG > 0.0


def test_slippage_bps_derives_half_spread_when_present(agent):
    # Live L2 spread present → half-spread (+ fixed impact, currently 0).
    assert agent._paper_slippage_bps(_feat(spread_bps=8.0)) == pytest.approx(4.0)


def test_slippage_usd_matches_bps(agent):
    size, px = 0.01, 50_000.0
    usd = agent._paper_slippage_usd(size, px, _feat())
    assert usd == pytest.approx(abs(size * px) * HONEST_SLIPPAGE_BPS_PER_LEG / 10_000.0)
    assert usd > 0.0


def test_entry_fill_records_nonzero_slippage(agent):
    ops = RedisOperations(agent.redis_client)
    ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
    ops.stream_add(hl_risk_approved("BTC"), _approved_payload(), maxlen=1000)
    agent.run_cycle()
    logs = [k for k in ops._r.keys("hl:trade_log:*")]
    assert logs, "expected a trade_log row from the fill"
    row = ops.hash_get(logs[0])
    assert float(row["slippage_bps"]) > 0.0, "paper fill must no longer record zero slippage"


def test_close_accounting_charges_slippage(agent):
    # Seed an open entry row, then close it: net must debit fee AND slippage.
    ops = RedisOperations(agent.redis_client)
    entry_px, size = 50_000.0, 0.01
    entry_fee = agent._paper_fee_usd(size, entry_px, "entry")
    ops.hash_set(
        hl_trade_log("t1"),
        {
            "symbol": "BTC",
            "side": "LONG",
            "size": str(size),
            "fill_px": str(entry_px),
            "fee_usd": str(entry_fee),
            "slippage_bps": str(HONEST_SLIPPAGE_BPS_PER_LEG),
        },
    )
    exit_px = 50_500.0
    acct = agent._paper_close_accounting("t1", exit_px)
    gross = (exit_px - entry_px) * size
    fee = float(acct["fee_usd"])
    net = float(acct["net_pnl_usd"])
    # net = gross - fee - slippage (+ funding≈0 here); slippage strictly positive.
    slippage_charged = gross - fee - net
    assert slippage_charged > 0.0
    assert net < gross - fee  # honest slippage makes the trade cheaper than fee-only


def test_session_equity_subtracts_slippage(agent):
    # The drawdown guard must see slippage as a real cost, not just fees — else it
    # undercounts cost exactly like the gross-only fee guard did on 2026-07-02.
    agent._realized_pnl_usd = 100.0
    agent._session_fees_usd = 5.0
    agent._session_slippage_usd = 7.0
    assert agent._session_equity() == pytest.approx(100.0 - 5.0 - 7.0)


# ── AC1: one owner (no stray fee literal) ───────────────────────────────────
def test_fee_helper_reads_the_single_owner():
    src = inspect.getsource(HLExecutorAgent._paper_fee_usd)
    assert "TAKER_FEE_BPS_PER_LEG" in src, "fee fallback must reference the one owner"
    assert "2.5" not in src, "no hardcoded fee literal in the paper fee helper"


def test_backtester_fee_default_is_the_same_owner():
    from backtest import pipeline_backtester

    assert pipeline_backtester._DEFAULT_TAKER_FEE_BPS == TAKER_FEE_BPS_PER_LEG


# ── AC4: harness ↔ paper parity ─────────────────────────────────────────────
def test_paper_harness_cost_parity():
    from backtest.config_adapter import _research_frame

    live = load_config().hyperliquid.target_planner_config()
    frame = _research_frame("M1", live)

    harness_rt = 2.0 * (float(frame["taker_fee_bps"]) + float(frame["slippage_bps"]))
    paper_rt = 2.0 * (float(live["taker_fee_entry_bps"]) + HONEST_SLIPPAGE_BPS_PER_LEG)

    assert harness_rt == pytest.approx(paper_rt)
    assert harness_rt == pytest.approx(_HONEST_ROUND_TRIP_BPS)
