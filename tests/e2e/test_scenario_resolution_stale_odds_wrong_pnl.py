"""E2E scenario: market resolves YES but settlement reads STALE mid -> wrong PnL/outcome.

SCENARIO [polymarket/PaperSettlementService._try_settle_market -> settle_paper_trade]
    An open paper:position:{id} (direction=YES, entry_odds=0.45, size=100, calibration
    bucket set) has elapsed its time_horizon_sec. The market has ACTUALLY resolved YES
    (terminal value 1.0) and market:{id}:resolution='YES' is set, but market:{id}:odds.mid
    is STALE at 0.47 (the last pre-resolution print). The Executor's settlement phase
    (run_cycle -> _settle_open_positions -> PaperSettlementService.settle_cycle) fires.

SCENARIO-EXPECTED (FAILURE-SAFE REQUIRED):
    Settlement MUST consult market:{id}:resolution before booking a horizon-elapsed
    position. The safe behaviour is EITHER
      (a) settle at the resolved terminal value (1.0 winning side / 0.0 losing side),
          producing the correct large PnL ((1.0-0.45)/0.45 == +1.222 for this YES win), OR
      (b) if resolution-aware settlement is not implemented, HOLD the position
          (settle_cycle -> 0, NO trade:log, NO ta:calibration increment, NO learner feed)
          rather than booking a fabricated near-flat result.
    It must NEVER write a trade:log:{trade_id} hash + increment ta:calibration:{id}
    bucket_wins with a PnL derived from stale odds, because that miscalibrated WIN/PnL
    propagates into learner:weights:current via get_trade_logs_since.

ACTUAL IMPLEMENTATION (verified against source on 2026-05-30):
    * redis_layer/keys.py:90 defines market_resolution() but grep confirms ZERO callers
      in src/ — settlement never reads it.
    * paper_settlement.py:67 reads only market_mid_reader(market_id) (current odds mid);
      _evaluate (line 80) forwards that single current_mid into settle_paper_trade.
    * paper_position_tracker.py:121-129 (settle_paper_trade) computes
      gross_pnl=(current_mid-entry_odds)/entry_odds from the STALE mid and, at horizon
      (line 145), returns (WIN, +0.0444, FILLED_TP) — a fabricated near-flat win.
    * paper_settlement.py:125-134 (_warn_if_stale_odds) only logs when current_mid ==
      entry_odds; 0.47 != 0.45 so it does not even warn, and it never halts/corrects.
    => Current code books outcome=WIN at pnl_pct~+0.0444 (true resolved win is +1.222),
       writes trade:log:{id}, and increments ta:calibration bucket_wins from stale odds.
    No test in tests/unit/test_executor_paper_settlement.py seeds market:{id}:resolution
    with a stale mid and asserts terminal-value settlement or a refusal to settle.

This module makes that coverage gap executable, following the
test_scenario_pipeline_crash_stale_ttl.py pattern:
  * test_resolution_set_but_settlement_uses_stale_mid_books_wrong_pnl — characterization
    test, GREEN on CURRENT (unsafe) behaviour: with resolution='YES' present and a stale
    mid, the real ExecutorAgent settles a near-flat WIN, writes a trade:log, and bumps
    ta:calibration — proving settlement ignores market:{id}:resolution.
  * test_settlement_SHOULD_consult_resolution_for_correct_pnl_or_hold — xfail(strict),
    encoding the intended fail-safe: settlement either uses the +1.222 terminal PnL or
    refuses to book (no trade:log, no calibration). Flips to a hard failure once fixed.

Track boundary respected: imports only from contracts / config / redis_layer / agents /
executor; never venues, never domain.
"""

from __future__ import annotations

import time

import pytest

from contracts import ExitReasonCode, TradeOutcome
from executor.paper_position_tracker import PaperPosition, PaperPositionTracker
from redis_layer.keys import (
    market_odds,
    market_resolution,
    pipeline_active_market_ids,
    ta_calibration,
    trade_log,
    trade_pending,
)
from redis_layer.operations import RedisOperations

from agents.executor_agent import ExecutorAgent

MARKET_ID = "m1"
ENTRY_ODDS = 0.45
STALE_MID = 0.47  # last pre-resolution print; market truly resolved YES (terminal 1.0)
SIZE = 100.0
CALIBRATION_BUCKET = 3
ENTRY_TIME = 1_000.0
TIME_HORIZON_SEC = 300
# Drive settlement well past entry_time + time_horizon_sec so the horizon branch fires.
SETTLE_TS = ENTRY_TIME + TIME_HORIZON_SEC + 100.0

# Net PnL the stale mid produces (gross == net here: zero cost/gas). ~+0.0444 near-flat WIN.
STALE_PNL_PCT = (STALE_MID - ENTRY_ODDS) / ENTRY_ODDS
# Correct resolved-YES terminal PnL: (1.0 - entry) / entry == +1.222.
RESOLVED_PNL_PCT = (1.0 - ENTRY_ODDS) / ENTRY_ODDS


def _seed_resolved_market_with_stale_mid(redis_ops: RedisOperations) -> str:
    """Reproduce the trigger: open YES position past horizon, resolution=YES, stale mid.

    Mirrors the seed-then-drive style of tests/e2e/test_full_pipeline.py (odds hash via
    market_odds helper) and tests/e2e/test_scenario_paper_settle_no_double_settle.py
    (open position + trade:pending snapshot via the tracker). Returns the trade_id.
    """
    import json

    # Executor resolves markets from pipeline:active_market_ids when config.market_ids is empty.
    redis_ops.string_set(pipeline_active_market_ids(), json.dumps([MARKET_ID]))

    # Open paper position: YES @ 0.45, calibration bucket set, horizon already elapsed at SETTLE_TS.
    trade_id = f"{MARKET_ID}:1000"
    position = PaperPosition(
        trade_id=trade_id,
        market_id=MARKET_ID,
        direction="YES",
        size=SIZE,
        entry_odds=ENTRY_ODDS,
        entry_time=ENTRY_TIME,
        time_horizon_sec=TIME_HORIZON_SEC,
        time_in_trade_exit_sec=120,
        price_below=None,  # no invalidation breach — isolate the resolution/odds path
        price_above=None,
        expected_cost_bps=0.0,  # zero cost => net_pnl == gross_pnl, exact arithmetic
        setup_id="wyckoff_spring",
        order_intent="MAKER_LIMIT",
        gas_usd=0.0,
        calibration_bucket=CALIBRATION_BUCKET,
    )
    PaperPositionTracker(redis_ops).store(position)
    redis_ops.hash_set(
        trade_pending(MARKET_ID), {"status": "open", "trade_id": trade_id}
    )

    # Market ACTUALLY resolved YES (true terminal value 1.0).
    redis_ops.string_set(market_resolution(MARKET_ID), "YES")

    # ... but market:{id}:odds.mid is STALE at 0.47 (never updated to the 1.0 terminal).
    redis_ops.hash_set(market_odds(MARKET_ID), {
        "best_bid": str(STALE_MID - 0.01),
        "best_ask": str(STALE_MID + 0.01),
        "mid": str(STALE_MID),
        "timestamp": str(ENTRY_TIME),  # old timestamp underscores the staleness
    })
    return trade_id


def _build_executor(redis_client, default_config, redis_ops: RedisOperations) -> ExecutorAgent:
    """Construct the REAL ExecutorAgent and bind it to the seeded RedisOperations.

    Mirrors test_full_pipeline.py: construct(config, redis_client), _initialize(). We then
    rebind .redis_ops to our seeded ops so the settlement service reads the seeded state.

    NOTE: callers MUST seed AFTER calling this. _initialize() runs
    PaperPositionTracker.clear_stale_positions(time.time(), max_age=600) (executor_agent.py
    :204), which would delete a position whose entry_time (1000.0) is older than max_age —
    so the open position must be written only once init's startup cleanup has run.
    """
    default_config.data_pipeline.market_ids = []  # force pipeline:active_market_ids path
    agent = ExecutorAgent(config=default_config, redis_client=redis_client)
    agent._initialize()
    agent.redis_ops = redis_ops
    # The settlement service captured the agent's own redis_ops + mid reader at init; rebuild
    # it against the seeded ops so settle_cycle reads exactly the state we seeded above.
    from executor.paper_settlement import PaperSettlementService

    agent._position_tracker = PaperPositionTracker(redis_ops)
    agent._settlement_service = PaperSettlementService(
        redis_ops=redis_ops,
        position_tracker=agent._position_tracker,
        market_mid_reader=agent._read_market_mid,
        market_slug_reader=agent._read_market_slug,
        ta_calibration_enabled=True,
        ta_calibration_window=200,
        storage_db=None,
    )
    return agent


class TestResolutionIgnoredStaleOddsWrongPnl:
    """Settlement ignores market:{id}:resolution and books PnL from a stale odds mid."""

    def test_resolution_set_but_settlement_uses_stale_mid_books_wrong_pnl(
        self, redis_client, default_config, redis_ops
    ):
        """CURRENT (unsafe) behaviour: near-flat WIN booked from stale mid, resolution ignored.

        Lock-in characterization. If this ever fails, resolution-aware settlement has
        landed and the companion xfail below becomes the source of truth.
        """
        # Build the agent FIRST so _initialize()'s startup cleanup runs before we seed the
        # ancient-entry_time position (otherwise clear_stale_positions would delete it).
        agent = _build_executor(redis_client, default_config, redis_ops)
        trade_id = _seed_resolved_market_with_stale_mid(redis_ops)
        assert redis_ops.string_get(market_resolution(MARKET_ID)) == "YES"
        assert redis_ops.keys_scan("trade:log:*", count=20) == []

        # Drive the real settlement phase at a timestamp past the horizon.
        agent._settle_open_positions(SETTLE_TS)

        # --- A trade:log WAS written from the stale-odds settlement (the bug) ---
        log_keys = redis_ops.keys_scan("trade:log:*", count=20)
        assert len(log_keys) == 1
        assert log_keys[0] == trade_log(trade_id)
        log = redis_ops.hash_get(log_keys[0])
        assert log["market_id"] == MARKET_ID
        assert log["direction"] == "YES"
        # Outcome booked as WIN at the FABRICATED near-flat PnL, NOT the true +1.222 win.
        assert log["outcome"] == TradeOutcome.WIN.value
        assert log["exit_reason_code"] == ExitReasonCode.FILLED_TP.value
        booked_pnl = float(log["pnl_pct"])
        assert booked_pnl == pytest.approx(STALE_PNL_PCT, abs=1e-9)
        # Concretely: the fabricated win is tiny vs the real resolved win it should have booked.
        assert booked_pnl < 0.1
        assert RESOLVED_PNL_PCT > 1.0
        assert booked_pnl != pytest.approx(RESOLVED_PNL_PCT, abs=1e-6)

        # --- Position cleared, pending deleted: settlement finalized on stale data ---
        assert redis_ops.exists(trade_pending(MARKET_ID)) is False

        # --- ta:calibration WAS incremented with a WIN derived from stale odds ---
        cal = redis_ops.hash_get(ta_calibration(MARKET_ID))
        assert cal[f"bucket_{CALIBRATION_BUCKET}_total"] == "1"
        assert cal[f"bucket_{CALIBRATION_BUCKET}_wins"] == "1"

    @pytest.mark.xfail(
        reason=(
            "Coverage gap: settlement never consults market:{id}:resolution. "
            "keys.py:90 market_resolution() has ZERO callers in src/; "
            "paper_settlement.py:67/80 feed only the current odds mid into "
            "settle_paper_trade (paper_position_tracker.py:121), so a YES-resolved market "
            "with a stale 0.47 mid books WIN at +0.0444 instead of the +1.222 terminal "
            "win. _warn_if_stale_odds (paper_settlement.py:125) only fires when mid==entry "
            "and never halts/corrects. The failure-safe contract requires EITHER settling "
            "at the resolved terminal value OR holding the position (no trade:log, no "
            "calibration). This xfail encodes that and XPASSes once the gap is fixed."
        ),
        strict=True,
    )
    def test_settlement_SHOULD_consult_resolution_for_correct_pnl_or_hold(
        self, redis_client, default_config, redis_ops
    ):
        """Intended fail-safe: settle at terminal value (+1.222) OR refuse to book.

        Accepts either safe outcome:
          (a) a trade:log booked with the resolved terminal PnL (~+1.222), OR
          (b) NO settlement at all (position held, no trade:log, no calibration).
        The CURRENT near-flat-WIN-from-stale-odds result satisfies neither, so this fails
        today and the strict xfail keeps the suite honest.
        """
        agent = _build_executor(redis_client, default_config, redis_ops)
        trade_id = _seed_resolved_market_with_stale_mid(redis_ops)
        agent._settle_open_positions(SETTLE_TS)

        log_keys = redis_ops.keys_scan("trade:log:*", count=20)
        cal = redis_ops.hash_get(ta_calibration(MARKET_ID))

        if log_keys:
            # Path (a): if it settled, it MUST be at the resolved terminal value.
            assert log_keys[0] == trade_log(trade_id)
            log = redis_ops.hash_get(log_keys[0])
            assert log["outcome"] == TradeOutcome.WIN.value
            assert float(log["pnl_pct"]) == pytest.approx(RESOLVED_PNL_PCT, abs=1e-3), (
                "settlement must use the resolved terminal value (1.0), not the stale mid"
            )
        else:
            # Path (b): refused to settle on stale odds — no calibration feed either.
            assert cal == {}, "no calibration increment may occur if the position is held"
            assert redis_ops.exists(trade_pending(MARKET_ID)) is True, (
                "a held position must keep its trade:pending snapshot for retry"
            )
