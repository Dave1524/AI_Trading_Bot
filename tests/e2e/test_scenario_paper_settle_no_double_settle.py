"""E2E: Redis failure during paper-settlement trade-log write retains position (no double-settle).

Scenario [polymarket/PaperSettlementService._write_redis_log]:
An open paper:position:{market_id} is past its time_horizon_sec and evaluates to a WIN.
The trade:log write to Redis raises (simulated by wrapping RedisOperations.hash_set so it
fails only for trade:log:* keys). We assert the idempotency / no-double-settle guarantee:

  Failed cycle (Redis broken for trade:log writes):
    1. _write_redis_log catches the exception and returns False
    2. _close_position returns False without clearing paper:position or updating ta:calibration
    3. paper:position:{market_id} remains in Redis
    4. trade:pending:{market_id} is NOT deleted
    5. ta:calibration:{market_id} is NOT incremented
    6. settle_cycle returns 0

  Next cycle (Redis healthy):
    Settlement fires again and completes normally, writing exactly ONE trade:log:{trade_id}.

Track boundary respected: imports only from contracts / executor / redis_layer (never venues).
"""

from __future__ import annotations

import pytest

from contracts import ExitReasonCode, TradeOutcome
from executor.paper_position_tracker import PaperPosition, PaperPositionTracker
from executor.paper_settlement import PaperSettlementService
from redis_layer.keys import (
    paper_position,
    ta_calibration,
    trade_log,
    trade_pending,
)


def _make_position(market_id: str = "m1", *, calibration_bucket: int = 3) -> PaperPosition:
    """Open WIN-bound position: YES @ 0.50 entry, settles profitably at mid 0.60."""
    return PaperPosition(
        trade_id=f"{market_id}:1000",
        market_id=market_id,
        direction="YES",
        size=10.0,
        entry_odds=0.50,
        entry_time=1_000.0,
        time_horizon_sec=300,
        time_in_trade_exit_sec=120,
        price_below=None,
        price_above=None,
        expected_cost_bps=0.0,
        setup_id="wyckoff_spring",
        order_intent="MAKER_LIMIT",
        gas_usd=0.0,
        calibration_bucket=calibration_bucket,
    )


def _make_service(redis_ops, *, mids: dict[str, float]) -> PaperSettlementService:
    """Settlement service with calibration enabled and no SQLite (Redis-only path)."""
    return PaperSettlementService(
        redis_ops=redis_ops,
        position_tracker=PaperPositionTracker(redis_ops),
        market_mid_reader=lambda mid: mids.get(mid),
        market_slug_reader=lambda mid: None,
        ta_calibration_enabled=True,
        ta_calibration_window=200,
        storage_db=None,
    )


class _TradeLogWriteFailure:
    """Wraps redis_ops.hash_set so it raises ONLY for trade:log:* keys.

    Installing this AFTER seeding lets the open position and trade:pending snapshot
    persist normally, while the settlement-time trade:log write fails — precisely
    simulating a Redis failure inside write_trade_log_to_redis (which calls hash_set).
    All other hash_set calls (e.g. calibration increment) pass through unchanged, so
    we can prove they never ran on the failed cycle.
    """

    def __init__(self, redis_ops) -> None:
        self._redis_ops = redis_ops
        self._original = redis_ops.hash_set
        self.armed = True

    def install(self) -> None:
        self._redis_ops.hash_set = self._patched

    def restore(self) -> None:
        self._redis_ops.hash_set = self._original

    def _patched(self, key: str, mapping: dict[str, str]) -> None:
        if self.armed and key.startswith("trade:log:"):
            raise RuntimeError("simulated Redis failure during trade log write")
        return self._original(key, mapping)


class TestRedisFailureDuringTradeLogWriteRetainsPosition:
    """No-double-settle: a failed trade:log write retains all state; next healthy cycle settles once."""

    def test_redis_failure_retains_position_then_settles_once_on_recovery(self, redis_ops):
        market_id = "m1"
        trade_id = f"{market_id}:1000"
        mids = {market_id: 0.60}  # WIN: 0.60 > 0.50 entry for YES

        service = _make_service(redis_ops, mids=mids)
        tracker = PaperPositionTracker(redis_ops)

        # --- SEED: open position past horizon + lightweight pending snapshot ---
        tracker.store(_make_position(market_id, calibration_bucket=3))
        redis_ops.hash_set(trade_pending(market_id), {"status": "open", "trade_id": trade_id})

        assert tracker.has_open(market_id) is True
        assert redis_ops.hash_get(trade_pending(market_id)) != {}
        assert redis_ops.keys_scan("trade:log:*", count=20) == []

        # --- INJECT: Redis fails only on trade:log writes ---
        failure = _TradeLogWriteFailure(redis_ops)
        failure.install()

        # --- DRIVE failed cycle: now_ts well past entry_time + time_horizon_sec (1000 + 300) ---
        settled = service.settle_cycle(now_ts=1_400.0, active_market_ids=[market_id])

        # --- ASSERT failed-cycle invariants (no double-settle guarantee) ---
        # (6) settle_cycle returns 0 — _close_position returned False
        assert settled == 0
        # (1)/(2) write failed -> no trade:log persisted
        assert redis_ops.keys_scan("trade:log:*", count=20) == []
        # (3) paper:position remains in Redis (position NOT cleared)
        assert tracker.has_open(market_id) is True
        assert redis_ops.exists(paper_position(market_id)) is True
        # (4) trade:pending NOT deleted
        assert redis_ops.hash_get(trade_pending(market_id)) != {}
        assert redis_ops.hash_get(trade_pending(market_id))["status"] == "open"
        # (5) ta:calibration NOT incremented (close aborted before calibration step)
        assert redis_ops.hash_get(ta_calibration(market_id)) == {}

        # --- RECOVER: Redis healthy again ---
        failure.restore()

        # --- DRIVE next cycle: settlement fires again and completes ---
        settled_again = service.settle_cycle(now_ts=1_500.0, active_market_ids=[market_id])

        # --- ASSERT exactly one trade:log written; state finalized exactly once ---
        assert settled_again == 1
        log_keys = redis_ops.keys_scan("trade:log:*", count=20)
        assert len(log_keys) == 1  # exactly one — no double-settle
        assert log_keys[0] == trade_log(trade_id)

        log = redis_ops.hash_get(log_keys[0])
        assert log["market_id"] == market_id
        assert log["direction"] == "YES"
        assert log["outcome"] == TradeOutcome.WIN.value
        assert log["exit_reason_code"] == ExitReasonCode.FILLED_TP.value
        assert log["filled"] == "1"

        # Position cleared, pending deleted, calibration incremented (WIN) — finalized once
        assert tracker.has_open(market_id) is False
        assert redis_ops.exists(paper_position(market_id)) is False
        assert redis_ops.hash_get(trade_pending(market_id)) == {}
        cal = redis_ops.hash_get(ta_calibration(market_id))
        assert cal["bucket_3_total"] == "1"
        assert cal["bucket_3_wins"] == "1"
