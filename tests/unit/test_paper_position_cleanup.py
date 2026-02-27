"""Unit tests for PR E: clear_stale_positions startup cleanup."""

import time
import pytest
from executor.paper_position_tracker import PaperPositionTracker, PaperPosition


def _pos(market_id: str, entry_time: float, **kwargs) -> PaperPosition:
    defaults = dict(
        trade_id="t1",
        market_id=market_id,
        direction="YES",
        size=10.0,
        entry_odds=0.55,
        entry_time=entry_time,
        time_horizon_sec=300,
        time_in_trade_exit_sec=120,
        price_below=None,
        price_above=None,
        expected_cost_bps=5.0,
        setup_id="s1",
        order_intent="MARKET",
        gas_usd=0.01,
    )
    defaults.update(kwargs)
    return PaperPosition(**defaults)


class TestClearStalePositions:
    """Requires redis_ops fixture from conftest.py."""

    def test_deletes_old_paper_position(self, redis_ops):
        from redis_layer.keys import paper_position
        tracker = PaperPositionTracker(redis_ops)
        now = time.time()
        old = 900  # 15 min ago
        p = _pos("m_old", now - old)
        tracker.store(p)
        assert redis_ops.exists(paper_position("m_old"))

        n = tracker.clear_stale_positions(now, max_age_sec=600)
        assert n >= 1
        assert not redis_ops.exists(paper_position("m_old"))

    def test_keeps_fresh_paper_position(self, redis_ops):
        from redis_layer.keys import paper_position
        tracker = PaperPositionTracker(redis_ops)
        now = time.time()
        fresh = 60  # 1 min ago
        p = _pos("m_fresh", now - fresh)
        tracker.store(p)
        assert redis_ops.exists(paper_position("m_fresh"))

        n = tracker.clear_stale_positions(now, max_age_sec=600)
        assert redis_ops.exists(paper_position("m_fresh"))
        # May have deleted last_trade keys if any existed
        assert tracker.load("m_fresh") is not None

    def test_deletes_executor_last_trade_keys(self, redis_ops):
        from redis_layer.keys import executor_last_trade
        redis_ops.string_set(executor_last_trade("m1"), "1", ttl=300)
        redis_ops.string_set(executor_last_trade("m2"), "1", ttl=300)
        assert redis_ops.exists(executor_last_trade("m1"))
        assert redis_ops.exists(executor_last_trade("m2"))

        tracker = PaperPositionTracker(redis_ops)
        n = tracker.clear_stale_positions(time.time(), max_age_sec=600)
        assert n >= 2
        assert not redis_ops.exists(executor_last_trade("m1"))
        assert not redis_ops.exists(executor_last_trade("m2"))

    def test_returns_deleted_count(self, redis_ops):
        from redis_layer.keys import paper_position, executor_last_trade
        tracker = PaperPositionTracker(redis_ops)
        now = time.time()
        old = 700
        p = _pos("m_old", now - old)
        tracker.store(p)
        redis_ops.string_set(executor_last_trade("m_x"), "1", ttl=300)

        n = tracker.clear_stale_positions(now, max_age_sec=600)
        assert n >= 2  # 1 paper + 1 last_trade
