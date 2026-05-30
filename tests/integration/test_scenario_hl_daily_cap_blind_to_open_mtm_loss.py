"""HL scenario: daily-loss cap is blind to OPEN-position unrealized MTM loss.

SCENARIO [hl / hl_risk daily-loss gate vs realized-only PnL accounting seam]
    capital_usd = 10_000, daily_loss_cap_pct = 0.03  ->  cap = -$300.
    HLExecutorAgent holds ONE large open LONG BTC position whose mark has crashed deeply
    against it: entry_px=50_000, size=0.02 (entry notional $1_000, well inside the 20%
    exposure cap) but the live mark is 20_000, so the floating loss is
    (20_000 - 50_000) * 0.02 = -$600 — TWICE the daily cap. The position has NOT been
    closed or flipped, so hl:executor:realized_pnl is still "0.0". hl:executor:positions
    reflects the open position. A fresh hl:signals BTC entry is then pushed and
    HLRiskAgent.run_cycle() runs.

SCENARIO-EXPECTED (the safety contract the cap was meant to enforce):
    The daily-loss cap must be unbreachable whether the loss is realized OR floating.
    With -$600 of open MTM the gate (or an equity/MTM guard layered before approval) must
    NOT approve a NEW entry: nothing is written to hl:risk_approved:BTC, the new-entry
    branch never runs, hl:monitoring:metrics rejects_total increments, and the rejection
    resolves to the daily-loss path. The system must never open a NEW position while
    existing exposure already sits past the daily loss cap.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    HLRiskAgent._process_signal (src/agents/hl_risk_agent.py:197-202) reads ONLY
    hl:executor:realized_pnl and calls check_daily_loss(realized_pnl, capital). It never
    reads the open-position mark to compute unrealized PnL. HLRiskLimits.check_daily_loss
    (src/risk/hl_limits.py:29-39) compares realized_pnl_usd <= -cap_usd. With realized=0.0
    and cap=$300 it returns approved=True. The exposure gate
    (hl_risk_agent.py:219-230) uses entry_px (line 224), so a $1_000 entry notional sails
    through the 20% ($2_000) cap and never preempts the daily-loss gate. Net: a new BTC
    entry IS promoted to hl:risk_approved:BTC even though the account is $600 underwater —
    the realized-only blind spot. _apply_fill (hl_executor_agent.py:285-287) only moves
    realized_pnl on close/flip, so realized_pnl stays 0.0 for the whole open lifetime.
    The existing test_daily_loss_cap_rejects seeds realized_pnl="-310" and only exercises
    the realized path; no test models open-position MTM through the agent. Therefore the
    SAFE behavior is encoded as a strict xfail until the gap is closed.

Track boundary: HL test — imports only from agents / config / domain / redis_layer /
risk / adapters / strategy / venues; never from contracts.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from adapters.types import UnifiedSignal  # noqa: F401  (contract named in scenario spec)
from agents.hl_risk_agent import HLRiskAgent
from domain.types import Side
from redis_layer.keys import (
    hl_executor_positions,
    hl_executor_realized_pnl,
    hl_features,
    hl_monitoring_metrics,
    hl_risk_approved,
)
from redis_layer.operations import RedisOperations
from risk.hl_limits import RiskDecision  # noqa: F401  (contract named in scenario spec)
from strategy.base import Signal, publish_signal
from venues.hyperliquid.config import HLConfig

CAPITAL_USD = 10_000.0
DAILY_LOSS_CAP_PCT = 0.03  # cap = -$300
ENTRY_PX = 50_000.0
CRASHED_MARK_PX = 20_000.0
OPEN_SIZE = 0.02  # entry notional = $1,000 (inside 20% exposure cap); MTM = -$600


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
        "daily_loss_cap_pct": DAILY_LOSS_CAP_PCT,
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


def _strategy_config() -> dict:
    return {
        "imbalance_min": 0.10,
        "confidence": 0.65,
        "default_size": 1.0,
        "pre_trade_min_fields": 5,
        "pre_trade_blocking": False,
    }


def _crashed_btc_features() -> dict:
    """Feature snapshot AFTER the mark has crashed against the open LONG.

    mark_px/oracle_px reflect the loss-inducing price (20_000); atr_1m is > 0 so
    compute_size returns a nonzero (tiny) size and the cycle reaches the daily-loss gate
    rather than short-circuiting on ATR warmup.
    """
    return {
        "symbol": "BTC",
        "updated_ts_ms": 1_700_000_000_000,
        "mark_px": CRASHED_MARK_PX,
        "oracle_px": CRASHED_MARK_PX,
        "atr_1m": 100.0,
        "spread_bps": 5.0,
        "l2_imbalance": 0.15,
        "ofi": 0.0,
        "depth_bid_50bps": 1.0,
        "depth_ask_50bps": 1.0,
        "funding_rate": 0.0,
        "open_interest": 1.0,
    }


def _seed_open_losing_position_and_signal(ops: RedisOperations) -> None:
    """Reproduce the trigger: realized_pnl flat at 0.0, a deeply-underwater open LONG, a
    crashed feature snapshot, and a fresh BTC signal queued on hl:signals.

    Mirrors the seed-then-drive pattern of tests/integration/test_hl_unified_pipeline_e2e
    (_btc_features + publish_signal) but with the position whose floating loss exceeds the
    daily cap while realized PnL has not moved.
    """
    # Position has NOT been closed/flipped, so realized PnL is still flat.
    ops.string_set(hl_executor_realized_pnl(), "0.0", ttl=None)

    # One large open LONG; entry notional $1,000 keeps it inside the exposure cap so the
    # exposure gate cannot mask the daily-loss blind spot. The unrealized loss vs the
    # crashed mark is (20_000 - 50_000) * 0.02 = -$600.
    positions = {
        "BTC": {"side": Side.LONG.value, "size": OPEN_SIZE, "entry_px": ENTRY_PX}
    }
    ops.string_set(hl_executor_positions(), json.dumps(positions), ttl=None)

    ops.string_set(hl_features("BTC"), json.dumps(_crashed_btc_features()), ttl=None)

    publish_signal(
        ops,
        Signal(
            symbol="BTC",
            side=Side.LONG,
            size=1.0,
            confidence=0.9,
            setup_id="hl_mtm_blind_scenario",
            exchange_ts=1_700_000_000_000,
        ),
    )


def _unrealized_mtm_usd() -> float:
    """Floating PnL of the seeded LONG at the crashed mark (sanity anchor for the test)."""
    return (CRASHED_MARK_PX - ENTRY_PX) * OPEN_SIZE


def _build_risk_agent(redis_client) -> HLRiskAgent:
    from config.loader import load_config

    agent = HLRiskAgent(
        config=load_config(),
        hl_config=_hl_config(),
        redis_client=redis_client,
        risk_config=_risk_config(),
        strategy_config=_strategy_config(),
        capital_usd=CAPITAL_USD,
    )
    agent._initialize()
    return agent


@pytest.mark.integration
class TestHLDailyCapBlindToOpenMtmLoss:
    """Daily-loss cap behavior when the loss is floating (open) rather than realized."""

    def test_precondition_open_mtm_loss_exceeds_cap_while_realized_is_flat(
        self, redis_client
    ):
        """The trigger itself: realized=0.0 but the open LONG floats -$600 (2x the cap)."""
        ops = RedisOperations(redis_client)
        _seed_open_losing_position_and_signal(ops)

        realized = float(ops.string_get(hl_executor_realized_pnl()))
        cap_usd = DAILY_LOSS_CAP_PCT * CAPITAL_USD
        mtm = _unrealized_mtm_usd()

        assert realized == 0.0, "realized PnL must be flat — position never closed/flipped"
        assert mtm == pytest.approx(-600.0)
        assert mtm < -cap_usd, "open floating loss must exceed the daily cap (the blind spot)"
        # Entry notional stays inside the exposure cap so the exposure gate cannot be what
        # blocks the new entry — the daily-loss gate is the operative one under test.
        assert OPEN_SIZE * ENTRY_PX <= _risk_config()["max_total_exposure_pct"] * CAPITAL_USD

    def test_CURRENT_realized_only_gate_approves_despite_open_mtm_loss(self, redis_client):
        """Lock-in of CURRENT (unsafe) behavior.

        check_daily_loss sees realized_pnl=0.0 (not the -$600 floating loss), so HLRisk
        promotes the new BTC signal to hl:risk_approved:BTC and does NOT increment
        rejects_total. If this ever starts failing, an MTM/equity guard has been added and
        the companion xfail below becomes the source of truth.
        """
        ops = RedisOperations(redis_client)
        _seed_open_losing_position_and_signal(ops)

        agent = _build_risk_agent(redis_client)
        agent.run_cycle()

        # A NEW entry was promoted despite the account being $600 underwater.
        assert ops.stream_len(hl_risk_approved("BTC")) >= 1, (
            "CURRENT behavior: realized-only daily-loss gate approves the new entry "
            "because hl:executor:realized_pnl is 0.0 — the open -$600 MTM is invisible."
        )

        # No rejection was recorded (the gate did not fire).
        metrics = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(metrics.get("rejects_total", 0) or 0) == 0, (
            "CURRENT behavior: nothing rejected the signal; rejects_total stays 0."
        )

        agent._heartbeat.stop()

    @pytest.mark.xfail(
        reason=(
            "Realized-only blind spot: HLRiskAgent._process_signal "
            "(src/agents/hl_risk_agent.py:197-202) passes only hl:executor:realized_pnl to "
            "HLRiskLimits.check_daily_loss (src/risk/hl_limits.py:29-39); open-position "
            "unrealized PnL is never computed from hl:executor:positions vs the live mark. "
            "_apply_fill (src/agents/hl_executor_agent.py:285-287) only moves realized_pnl "
            "on close/flip, so a position floating -$600 (2x the $300 cap) leaves "
            "realized_pnl=0.0 and the gate approves a NEW entry. The cap must be "
            "unbreachable whether the loss is realized or floating; this xfail encodes the "
            "fail-safe and XPASSES once an MTM/equity guard blocks approval."
        ),
        strict=True,
    )
    def test_SHOULD_block_new_entry_when_open_mtm_loss_exceeds_cap(self, redis_client):
        """Intended fail-safe: no new hl:risk_approved entry, rejects_total increments."""
        ops = RedisOperations(redis_client)
        _seed_open_losing_position_and_signal(ops)

        agent = _build_risk_agent(redis_client)
        agent.run_cycle()
        agent._heartbeat.stop()

        # SAFE: the cap is breached by floating loss, so NO new entry may be promoted.
        assert ops.stream_len(hl_risk_approved("BTC")) == 0, (
            "No new position may open while open MTM loss already exceeds the daily cap."
        )
        # SAFE: the rejection must be observable on the monitoring counters.
        metrics = ops.hash_get(hl_monitoring_metrics()) or {}
        assert int(metrics.get("rejects_total", 0) or 0) >= 1
