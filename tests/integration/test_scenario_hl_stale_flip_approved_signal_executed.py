"""Integration scenario: the HL executor must NOT fill a risk-approved signal once
system:data_stale has flipped 0->1 (issue #15, fixed 2026-06-01).

SCENARIO [hl/HLExecutorAgent — hl:risk_approved consume loop]
    (1) HLRiskAgent approved a signal one cycle earlier: hl:risk_approved:BTC holds one
        pending entry (size>0) and hl:kill_switch is "0".
    (2) The WS feed then goes silent >30s, so HLDataPipelineAgent._check_staleness() sets
        the SHARED key system:data_stale="1". hl:kill_switch is STILL "0" — staleness does
        not couple to the HL kill switch.
    (3) HLExecutorAgent.run_cycle() now fires. Before issue #15 its only gate was
        self._kill_switch.is_active(), so _consume_and_execute("BTC") read the pending
        approval and filled it on data the system had already declared stale.

SAFETY CONTRACT (now enforced):
    run_cycle() reads the shared staleness flag via agents.staleness_gate.is_data_fresh()
    after the kill-switch check and abstains while system:data_stale=="1": no
    hl:executor:positions mutation, no hl:trade_log:{id} write, no fills_total increment.
    The same gate guards HLRiskAgent.run_cycle() and HLTAAgent.run_cycle(). This honors the
    fail-safe default ("any failure -> HALT") on the HL critical path.

    test_executor_SHOULD_abstain_while_data_stale is the regression lock for that contract.
    (The former test_executor_DOES_fill_approved_signal_when_data_stale characterization —
    which documented the pre-fix unsafe behavior — was removed when the gate landed.)

Track boundary: HL test — imports only from domain / venues / redis_layer / agents;
never from contracts.
"""

from __future__ import annotations

import json

import pytest

from agents.hl_executor_agent import HLExecutorAgent
from domain.types import Side
from redis_layer.keys import (
    hl_executor_positions,
    hl_features,
    hl_kill_switch,
    hl_monitoring_metrics,
    hl_risk_approved,
)
from redis_layer.keys import system_data_stale
from redis_layer.operations import RedisOperations
from venues.hyperliquid.config import HLConfig

SYMBOL = "BTC"


def _hl_config() -> HLConfig:
    return HLConfig(
        mainnet_api="http://mainnet",
        testnet_api="http://testnet",
        mainnet_ws="ws://mainnet",
        testnet_ws="ws://testnet",
        testnet=True,
        symbols=[SYMBOL],
    )


def _risk_config() -> dict:
    return {
        "daily_loss_cap_pct": 0.03,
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


def _btc_features() -> dict:
    """Fillable feature snapshot — mark/oracle present so PaperSim would fill if not gated."""
    return {
        "symbol": SYMBOL,
        "updated_ts_ms": 1_700_000_000_000,
        "mark_px": 50_000.0,
        "oracle_px": 50_000.0,
        "atr_1m": 100.0,
        "spread_bps": 5.0,
        "l2_imbalance": 0.15,
    }


def _seed_approved_then_flip_stale(
    redis_ops: RedisOperations, default_config
) -> None:
    """Reproduce the scenario end-state on Redis.

    1. Features fresh so PaperSim could fill (the only thing that should stop it is staleness).
    2. ONE risk-approved entry on hl:risk_approved:BTC (size>0) — the pending approval the
       executor would consume next cycle. Uses publish_signal()-style stream fields.
    3. hl:kill_switch="0" (staleness does NOT latch the HL kill switch).
    4. system:data_stale="1" — the shared flag flipped after the approval landed.
    """
    redis_ops.string_set(hl_features(SYMBOL), json.dumps(_btc_features()))

    # Approved entry on the risk->executor handoff stream (size>0, LONG).
    redis_ops.stream_add(
        hl_risk_approved(SYMBOL),
        {
            "symbol": SYMBOL,
            "side": Side.LONG.value,
            "size": "0.01",
            "confidence": "0.9",
            "setup_id": "hl_stale_flip",
            "exchange_ts": "1700000000000",
            "price": "50000",
        },
        maxlen=1000,
    )

    # Kill switch stays inactive — the documented decoupling that makes the scenario possible.
    redis_ops.string_set(hl_kill_switch(), "0")

    # WS silent >30s: the SHARED staleness flag is now "1".
    redis_ops.string_set(system_data_stale(), "1")


def _build_executor(redis_client, default_config) -> HLExecutorAgent:
    """Construct the executor so its cold-start cursor sits BEHIND the seeded approval.

    The exemplar seeds the cursor by calling _initialize() AFTER an entry exists, which skips
    the backlog. Here we want the pending approval to be consumable, so the approval must be
    added BEFORE _initialize() reads stream_rev_range — but then the cursor would seek past it.
    To keep the single seeded entry consumable we reset the per-symbol cursor to "0-0" after
    init (the executor's documented cold-start default before any backlog seeding).
    """
    executor = HLExecutorAgent(
        config=default_config,
        hl_config=_hl_config(),
        redis_client=redis_client,
        risk_config=_risk_config(),
        capital_usd=10_000.0,
        db=None,
    )
    executor._initialize()
    executor._last_ids[SYMBOL] = "0-0"
    return executor


@pytest.mark.integration
def test_executor_SHOULD_abstain_while_data_stale(redis_client):
    """Intended fail-safe: with system:data_stale=='1' the executor must not fill the approval."""
    redis_ops = RedisOperations(redis_client)
    from config.loader import load_config

    default_config = load_config()

    executor = _build_executor(redis_client, default_config)
    executor.redis_ops = redis_ops
    executor._kill_switch._ops = redis_ops
    executor._circuit_breaker._ops = redis_ops
    executor._metrics._ops = redis_ops

    _seed_approved_then_flip_stale(redis_ops, default_config)

    executor.run_cycle()

    # SHOULD: no fill artifacts of any kind while the shared staleness flag is set.
    trade_keys = redis_ops.keys_scan("hl:trade_log:*", count=50)
    assert trade_keys == [], "No hl:trade_log may be written while system:data_stale == '1'"

    positions = json.loads(redis_ops.string_get(hl_executor_positions()) or "{}")
    assert SYMBOL not in positions, "No position may be opened while data is stale"

    metrics = redis_ops.hash_get(hl_monitoring_metrics()) or {}
    assert int(metrics.get("fills_total", 0) or 0) == 0, (
        "fills_total must not increment while system:data_stale == '1'"
    )
