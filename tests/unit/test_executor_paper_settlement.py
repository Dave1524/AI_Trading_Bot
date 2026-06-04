"""Unit tests for paper_settlement — per-cycle settlement orchestration."""

from __future__ import annotations

import json
from typing import Optional

import pytest

from contracts import ExitReasonCode, TradeOutcome
from executor.paper_position_tracker import PaperPosition, PaperPositionTracker
from executor.paper_settlement import PaperSettlementService
from redis_layer.keys import (
    paper_position,
    ta_calibration,
    trade_pending,
    trade_log,
)
from storage.database import DatabaseManager


def _make_position(
    *,
    market_id: str = "m1",
    direction: str = "YES",
    entry_odds: float = 0.50,
    entry_time: float = 1_000.0,
    time_horizon_sec: int = 300,
    time_in_trade_exit_sec: int = 120,
    price_below: Optional[float] = None,
    price_above: Optional[float] = None,
    expected_cost_bps: float = 0.0,
    setup_id: str = "wyckoff_spring",
    order_intent: str = "MAKER_LIMIT",
    size: float = 10.0,
    gas_usd: float = 0.0,
    hypothesis_ids: Optional[str] = None,
    calibration_bucket: Optional[int] = None,
    decision_ids: Optional[str] = None,
) -> PaperPosition:
    return PaperPosition(
        trade_id=f"{market_id}:1000",
        market_id=market_id,
        direction=direction,
        size=size,
        entry_odds=entry_odds,
        entry_time=entry_time,
        time_horizon_sec=time_horizon_sec,
        time_in_trade_exit_sec=time_in_trade_exit_sec,
        price_below=price_below,
        price_above=price_above,
        expected_cost_bps=expected_cost_bps,
        setup_id=setup_id,
        order_intent=order_intent,
        gas_usd=gas_usd,
        hypothesis_ids=hypothesis_ids,
        calibration_bucket=calibration_bucket,
        decision_ids=decision_ids,
    )


def _make_service(
    redis_ops,
    *,
    mids: Optional[dict[str, float]] = None,
    slugs: Optional[dict[str, str]] = None,
    storage_db: Optional[DatabaseManager] = None,
    ta_calibration_enabled: bool = True,
    ta_calibration_window: int = 200,
) -> tuple[PaperSettlementService, PaperPositionTracker]:
    mids = mids or {}
    slugs = slugs or {}
    tracker = PaperPositionTracker(redis_ops)
    service = PaperSettlementService(
        redis_ops=redis_ops,
        position_tracker=tracker,
        market_mid_reader=lambda mid: mids.get(mid),
        market_slug_reader=lambda mid: slugs.get(mid),
        ta_calibration_enabled=ta_calibration_enabled,
        ta_calibration_window=ta_calibration_window,
        storage_db=storage_db,
    )
    return service, tracker


@pytest.fixture
def sqlite_db(tmp_path):
    db = DatabaseManager(str(tmp_path / "test.db"))
    db.initialize()
    return db


class TestPaperSettlementService:
    """settle_cycle returns settled count, side-effects Redis + SQLite + tracker."""

    def test_no_position_for_market_returns_zero(self, redis_ops):
        service, _ = _make_service(redis_ops, mids={"m1": 0.55})
        assert service.settle_cycle(now_ts=1_500.0, active_market_ids=["m1"]) == 0

    def test_missing_market_mid_retains_position(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={})  # no mid for m1
        tracker.store(_make_position())

        assert service.settle_cycle(now_ts=2_000.0, active_market_ids=["m1"]) == 0
        assert tracker.has_open("m1") is True

    def test_hold_path_within_window_retains_position_no_trade_log(self, redis_ops):
        # entry_time=1000, now=1050 (50s in), horizon=300, exit_sec=120 — hold window
        service, tracker = _make_service(redis_ops, mids={"m1": 0.55})
        tracker.store(_make_position())

        settled = service.settle_cycle(now_ts=1_050.0, active_market_ids=["m1"])

        assert settled == 0
        assert tracker.has_open("m1") is True
        assert redis_ops.keys_scan("trade:log:*", count=10) == []

    def test_settle_win_writes_trade_log_and_deletes_pending(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={"m1": 0.60})
        tracker.store(_make_position(entry_odds=0.50))
        # Seed trade:pending so we can assert deletion
        redis_ops.hash_set(trade_pending("m1"), {"status": "open"})

        # now_ts >= entry_time + time_horizon (300) → settle by horizon, profitable
        settled = service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        assert settled == 1
        keys = redis_ops.keys_scan("trade:log:*", count=10)
        assert len(keys) == 1
        log = redis_ops.hash_get(keys[0])
        assert log["market_id"] == "m1"
        assert log["direction"] == "YES"
        assert log["outcome"] == TradeOutcome.WIN.value
        assert tracker.has_open("m1") is False
        assert redis_ops.hash_get(trade_pending("m1")) == {}

    def test_settle_loss_writes_loss_outcome(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={"m1": 0.40})
        tracker.store(_make_position(entry_odds=0.50))

        settled = service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        assert settled == 1
        log = redis_ops.hash_get(redis_ops.keys_scan("trade:log:*", count=10)[0])
        assert log["outcome"] == TradeOutcome.LOSS.value

    def test_settle_invalidation_breach_writes_loss(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={"m1": 0.40})
        # price_below=0.45; mid=0.40 trips invalidation immediately
        tracker.store(_make_position(entry_odds=0.50, price_below=0.45))

        settled = service.settle_cycle(now_ts=1_050.0, active_market_ids=["m1"])

        assert settled == 1
        log = redis_ops.hash_get(redis_ops.keys_scan("trade:log:*", count=10)[0])
        assert log["outcome"] == TradeOutcome.LOSS.value
        assert log["exit_reason_code"] == ExitReasonCode.INVALIDATION.value

    def test_calibration_bucket_increment_on_win(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={"m1": 0.60})
        tracker.store(
            _make_position(entry_odds=0.50, calibration_bucket=3)
        )

        service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        cal = redis_ops.hash_get(ta_calibration("m1"))
        assert cal["bucket_3_total"] == "1"
        assert cal["bucket_3_wins"] == "1"

    def test_calibration_bucket_increment_on_loss_total_only(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={"m1": 0.40})
        tracker.store(
            _make_position(entry_odds=0.50, calibration_bucket=3)
        )

        service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        cal = redis_ops.hash_get(ta_calibration("m1"))
        assert cal["bucket_3_total"] == "1"
        assert cal["bucket_3_wins"] == "0"

    def test_no_calibration_when_bucket_none(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={"m1": 0.60})
        tracker.store(_make_position(entry_odds=0.50, calibration_bucket=None))

        service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        assert redis_ops.hash_get(ta_calibration("m1")) == {}

    def test_no_calibration_when_disabled(self, redis_ops):
        service, tracker = _make_service(
            redis_ops, mids={"m1": 0.60}, ta_calibration_enabled=False
        )
        tracker.store(_make_position(entry_odds=0.50, calibration_bucket=3))

        service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        assert redis_ops.hash_get(ta_calibration("m1")) == {}

    def test_hypothesis_outcomes_written_when_storage_db_present(self, redis_ops, sqlite_db):
        service, tracker = _make_service(
            redis_ops, mids={"m1": 0.60}, storage_db=sqlite_db
        )
        tracker.store(
            _make_position(entry_odds=0.50, hypothesis_ids=json.dumps(["odds_lag"]))
        )

        service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        cursor = sqlite_db.execute("SELECT market_id, outcome, hypothesis_ids FROM hypothesis_outcomes")
        rows = cursor.fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "m1"
        assert rows[0][1] == TradeOutcome.WIN.value
        assert rows[0][2] == '["odds_lag"]'

    def test_no_hypothesis_outcomes_when_no_storage_db(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={"m1": 0.60}, storage_db=None)
        tracker.store(_make_position(entry_odds=0.50, hypothesis_ids=json.dumps(["x"])))

        # Should not raise even though no DB is wired in
        settled = service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])
        assert settled == 1

    def test_trade_log_written_to_sqlite_when_storage_db_present(self, redis_ops, sqlite_db):
        service, tracker = _make_service(
            redis_ops, mids={"m1": 0.60}, storage_db=sqlite_db
        )
        tracker.store(_make_position(entry_odds=0.50))

        service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        cursor = sqlite_db.execute("SELECT market_id, outcome FROM trades")
        rows = cursor.fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "m1"

    def test_multiple_markets_settled_independently(self, redis_ops):
        service, tracker = _make_service(redis_ops, mids={"m1": 0.60, "m2": 0.40})
        tracker.store(_make_position(market_id="m1", entry_odds=0.50))
        tracker.store(_make_position(market_id="m2", entry_odds=0.50))

        settled = service.settle_cycle(
            now_ts=1_400.0, active_market_ids=["m1", "m2"]
        )

        assert settled == 2
        assert len(redis_ops.keys_scan("trade:log:*", count=10)) == 2

    def test_market_slug_included_in_trade_log(self, redis_ops):
        service, tracker = _make_service(
            redis_ops, mids={"m1": 0.60}, slugs={"m1": "test-market-slug"}
        )
        tracker.store(_make_position(entry_odds=0.50))

        service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        log = redis_ops.hash_get(redis_ops.keys_scan("trade:log:*", count=10)[0])
        assert log["market_slug"] == "test-market-slug"


class TestLlmValueAttribution:
    """Story 227 Step 3: settlement attributes realized PnL back to the narrative
    decision_id(s) stored on the position — after the Redis log write, failure-isolated."""

    def test_attributes_when_decision_ids_present(self, redis_ops):
        from redis_layer.keys import system_metrics_llm_returns

        service, tracker = _make_service(redis_ops, mids={"m1": 0.60})
        tracker.store(
            _make_position(
                entry_odds=0.50,
                size=10.0,
                decision_ids=json.dumps(["narrative:m1:1717000000000"]),
            )
        )

        settled = service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        assert settled == 1
        raw = redis_ops.sorted_set_rev_range_by_rank(
            system_metrics_llm_returns("narrative"), 0, -1, withscores=True
        )
        assert len(raw) == 1
        member, _score = raw[0]
        assert member.split("|")[0] == "narrative:m1:1717000000000"

    def test_no_attribution_when_decision_ids_none(self, redis_ops):
        from redis_layer.keys import system_metrics_llm_returns

        service, tracker = _make_service(redis_ops, mids={"m1": 0.60})
        tracker.store(_make_position(entry_odds=0.50, decision_ids=None))

        settled = service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        assert settled == 1
        assert (
            redis_ops.sorted_set_rev_range_by_rank(
                system_metrics_llm_returns("narrative"), 0, -1, withscores=True
            )
            == []
        )

    def test_no_attribution_when_decision_ids_empty_array(self, redis_ops):
        from redis_layer.keys import system_metrics_llm_returns

        service, tracker = _make_service(redis_ops, mids={"m1": 0.60})
        tracker.store(_make_position(entry_odds=0.50, decision_ids="[]"))

        service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        assert (
            redis_ops.sorted_set_rev_range_by_rank(
                system_metrics_llm_returns("narrative"), 0, -1, withscores=True
            )
            == []
        )

    def test_attribution_failure_does_not_abort_settlement(self, redis_ops, monkeypatch):
        # Force attribute_settlement to raise; the trade log must STILL be written
        # and the position cleared (attribution is best-effort).
        import executor.paper_settlement as ps

        def _boom(*args, **kwargs):
            raise RuntimeError("attribution down")

        monkeypatch.setattr(ps, "attribute_settlement", _boom)

        service, tracker = _make_service(redis_ops, mids={"m1": 0.60})
        tracker.store(
            _make_position(
                entry_odds=0.50, decision_ids=json.dumps(["narrative:m1:1717000000000"])
            )
        )

        settled = service.settle_cycle(now_ts=1_400.0, active_market_ids=["m1"])

        assert settled == 1
        assert len(redis_ops.keys_scan("trade:log:*", count=10)) == 1
        assert tracker.has_open("m1") is False
