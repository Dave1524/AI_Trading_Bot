"""Unit tests for market lifecycle state machine."""

import time
import pytest

from data_pipeline.market_lifecycle import (
    MarketLifecycle,
    LifecycleState,
    MarketLifecycleData,
    STOP_ORDERS_SEC,
    PRE_FETCH_SEC,
    POST_RESOLUTION_SEC,
)


class TestMarketLifecycle:
    def test_initial_state_is_waiting(self):
        lc = MarketLifecycle()
        assert lc.state == LifecycleState.WAITING
        assert not lc.is_trading_allowed()

    def test_activate_market(self):
        lc = MarketLifecycle()
        resolution = time.time() + 300  # 5 min from now
        lc.activate_market("m1", resolution)
        assert lc.state == LifecycleState.TRADING
        assert lc.current_market_id == "m1"
        assert lc.is_trading_allowed()

    def test_transition_at_t_minus_30(self):
        lc = MarketLifecycle()
        resolution = time.time() + 25  # Only 25s left
        lc.activate_market("m1", resolution)
        lc.tick()
        assert lc.state == LifecycleState.TRANSITIONING
        assert not lc.is_trading_allowed()

    def test_waiting_after_resolution(self):
        lc = MarketLifecycle()
        resolution = time.time() - 1  # Already past
        lc.activate_market("m1", resolution)
        lc.tick()  # → transitioning
        lc.tick()  # → waiting
        assert lc.state == LifecycleState.WAITING

    def test_stays_trading_when_far_from_resolution(self):
        lc = MarketLifecycle()
        resolution = time.time() + 200  # 200s left
        lc.activate_market("m1", resolution)
        lc.tick()
        assert lc.state == LifecycleState.TRADING

    def test_set_next_market(self):
        lc = MarketLifecycle()
        lc.activate_market("m1", time.time() + 300)
        lc.set_next_market("m2")
        assert lc.data.next_market_id == "m2"

    def test_should_prefetch(self):
        lc = MarketLifecycle()
        # 80s before resolution → should prefetch
        resolution = time.time() + 80
        lc.activate_market("m1", resolution)
        assert lc.should_prefetch()

    def test_no_prefetch_when_next_set(self):
        lc = MarketLifecycle()
        resolution = time.time() + 80
        lc.activate_market("m1", resolution)
        lc.set_next_market("m2")
        assert not lc.should_prefetch()

    def test_no_prefetch_when_far(self):
        lc = MarketLifecycle()
        resolution = time.time() + 200
        lc.activate_market("m1", resolution)
        assert not lc.should_prefetch()

    def test_time_to_resolution(self):
        lc = MarketLifecycle()
        resolution = time.time() + 100
        lc.activate_market("m1", resolution)
        ttr = lc.time_to_resolution()
        assert ttr is not None
        assert 99 <= ttr <= 101

    def test_serialization(self):
        lc = MarketLifecycle()
        lc.activate_market("m1", time.time() + 300)
        json_str = lc.data.to_json()

        restored = MarketLifecycleData.from_json(json_str)
        assert restored.state == LifecycleState.TRADING
        assert restored.current_market_id == "m1"

    def test_restore(self):
        lc = MarketLifecycle()
        data = MarketLifecycleData(
            state=LifecycleState.TRANSITIONING,
            current_market_id="m1",
            resolution_time=time.time() + 10,
        )
        lc.restore(data)
        assert lc.state == LifecycleState.TRANSITIONING
        assert lc.current_market_id == "m1"
