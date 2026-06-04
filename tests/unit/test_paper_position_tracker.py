"""Unit tests for PaperPosition, settle_paper_trade, and PaperPositionTracker."""

import pytest
from executor.paper_position_tracker import PaperPosition, settle_paper_trade
from contracts import TradeOutcome, ExitReasonCode


# ── Helpers ────────────────────────────────────────────────────────────────

def _pos(**kwargs) -> PaperPosition:
    defaults = dict(
        trade_id="t1", market_id="m1", direction="YES", size=10.0,
        entry_odds=0.55, entry_time=1000.0,
        time_horizon_sec=300, time_in_trade_exit_sec=120,
        price_below=None, price_above=None,
        expected_cost_bps=5.0, setup_id="s1",
        order_intent="MARKET", gas_usd=0.01,
    )
    defaults.update(kwargs)
    return PaperPosition(**defaults)


def _settle(direction="YES", entry_odds=0.55, current_mid=0.62,
            elapsed=310, price_below=None, price_above=None):
    return settle_paper_trade(
        entry_odds=entry_odds, direction=direction, current_mid=current_mid,
        entry_time=0.0, now_ts=float(elapsed),
        price_below=price_below, price_above=price_above,
        time_in_trade_exit_sec=120, time_horizon_sec=300,
    )


# ── YES direction ───────────────────────────────────────────────────────────

class TestSettleYes:
    def test_win(self):
        outcome, pnl, code = _settle(direction="YES", entry_odds=0.55, current_mid=0.62)
        assert outcome == TradeOutcome.WIN
        assert code == ExitReasonCode.FILLED_TP
        assert abs(pnl - (0.62 - 0.55) / 0.55) < 1e-9

    def test_loss(self):
        outcome, pnl, code = _settle(direction="YES", entry_odds=0.55, current_mid=0.48)
        assert outcome == TradeOutcome.LOSS
        assert code == ExitReasonCode.FILLED_SL
        assert pnl < 0

    def test_near_one_odds(self):
        """YES at 0.98 — pnl is tiny but formula must not blow up."""
        outcome, pnl, code = _settle(direction="YES", entry_odds=0.98, current_mid=0.99)
        assert pnl == pytest.approx((0.99 - 0.98) / 0.98, rel=1e-6)


# ── NO direction ────────────────────────────────────────────────────────────

class TestSettleNo:
    def test_win(self):
        """NO profits when odds fall."""
        outcome, pnl, code = _settle(direction="NO", entry_odds=0.55, current_mid=0.48)
        assert outcome == TradeOutcome.WIN
        assert pnl == pytest.approx((0.55 - 0.48) / max(1.0 - 0.55, 0.01), rel=1e-6)

    def test_loss(self):
        """NO loses when odds rise."""
        outcome, pnl, code = _settle(direction="NO", entry_odds=0.55, current_mid=0.62)
        assert outcome == TradeOutcome.LOSS
        assert pnl < 0

    def test_near_zero_odds_denominator_guard(self):
        """NO at entry_odds=0.02 — denominator = max(0.98, 0.01) = 0.98, no division error."""
        outcome, pnl, code = _settle(direction="NO", entry_odds=0.02, current_mid=0.01)
        assert pnl == pytest.approx((0.02 - 0.01) / max(1.0 - 0.02, 0.01), rel=1e-6)
        assert outcome == TradeOutcome.WIN

    def test_near_one_odds_denominator_guard(self):
        """NO at entry_odds=0.99 — denominator clamps to max(0.01, 0.01) = 0.01."""
        outcome, pnl, code = _settle(direction="NO", entry_odds=0.99, current_mid=0.98)
        expected_denom = max(1.0 - 0.99, 0.01)  # 0.01
        assert pnl == pytest.approx((0.99 - 0.98) / expected_denom, rel=1e-6)


# ── Invalidation ────────────────────────────────────────────────────────────

class TestInvalidation:
    def test_price_below_breach(self):
        outcome, pnl, code = _settle(current_mid=0.51, price_below=0.53, elapsed=10)
        assert code == ExitReasonCode.INVALIDATION
        assert outcome == TradeOutcome.LOSS

    def test_price_above_breach(self):
        outcome, pnl, code = _settle(current_mid=0.59, price_above=0.57, elapsed=10)
        assert code == ExitReasonCode.INVALIDATION
        assert outcome == TradeOutcome.LOSS

    def test_invalidation_fires_before_time_checks(self):
        """Even at full horizon with a price breach, INVALIDATION wins."""
        outcome, pnl, code = _settle(current_mid=0.51, price_below=0.53, elapsed=310)
        assert code == ExitReasonCode.INVALIDATION

    def test_no_invalidation_when_inside_bounds(self):
        # At t=10s, within hold window → hold (None)
        result = _settle(current_mid=0.55, price_below=0.50, price_above=0.60, elapsed=10)
        assert result is None


# ── Hold window (settlement bug fix) ──────────────────────────────────────────

class TestHoldWindow:
    """Positions within hold window must not close — return None."""

    def test_hold_at_30s_negative_pnl(self):
        """t=30s, negative pnl → hold (no close)."""
        result = _settle(current_mid=0.48, elapsed=30)
        assert result is None

    def test_hold_at_30s_positive_pnl_below_tp(self):
        """t=30s, positive pnl below any TP threshold → hold (no close)."""
        result = _settle(current_mid=0.58, elapsed=30)
        assert result is None

    def test_hold_at_60s_bos_retest_style(self):
        """t=60s, bos_retest (no price levels), slight adverse move → hold."""
        result = _settle(
            current_mid=0.50,  # 0.505 -> 0.50, small adverse move
            entry_odds=0.505,
            elapsed=60,
            price_below=None,
            price_above=None,
        )
        assert result is None


# ── Time exits ──────────────────────────────────────────────────────────────

class TestTimeExits:
    def test_time_stop_losing_trade(self):
        """150 s elapsed, loss → TIME_STOP."""
        outcome, pnl, code = _settle(current_mid=0.48, elapsed=150)
        assert code == ExitReasonCode.TIME_STOP
        assert outcome == TradeOutcome.LOSS

    def test_time_stop_does_not_fire_when_profitable(self):
        """150 s elapsed but trade is profitable → hold (None), not TIME_STOP."""
        result = _settle(current_mid=0.65, elapsed=150)
        assert result is None

    def test_horizon_win(self):
        outcome, pnl, code = _settle(current_mid=0.65, elapsed=310)
        assert code == ExitReasonCode.FILLED_TP
        assert outcome == TradeOutcome.WIN

    def test_horizon_loss(self):
        outcome, pnl, code = _settle(current_mid=0.45, elapsed=310)
        assert code == ExitReasonCode.FILLED_SL
        assert outcome == TradeOutcome.LOSS


# ── Cost-aware outcome (Bug #2 regression) ─────────────────────────────────

class TestSettleCostAwareOutcome:
    def test_zero_edge_with_costs_is_loss(self):
        """0% gross P&L minus costs → negative net P&L → LOSS."""
        outcome, pnl, code = settle_paper_trade(
            entry_odds=0.55, direction="YES", current_mid=0.55,
            entry_time=0.0, now_ts=310.0,
            price_below=None, price_above=None,
            time_in_trade_exit_sec=120, time_horizon_sec=300,
            expected_cost_bps=100.0, gas_usd=0.01, position_size=10.0,
        )
        assert outcome == TradeOutcome.LOSS
        assert pnl < 0

    def test_small_edge_eaten_by_costs_is_loss(self):
        """Small positive gross P&L, but costs exceed it → LOSS."""
        outcome, pnl, code = settle_paper_trade(
            entry_odds=0.55, direction="YES", current_mid=0.556,  # ~1.09% gross edge
            entry_time=0.0, now_ts=310.0,
            price_below=None, price_above=None,
            time_in_trade_exit_sec=120, time_horizon_sec=300,
            expected_cost_bps=200.0, gas_usd=0.01, position_size=10.0,  # 2% + 0.1% costs
        )
        assert outcome == TradeOutcome.LOSS
        assert pnl < 0

    def test_large_edge_exceeds_costs_is_win(self):
        """Large positive gross P&L exceeding costs → WIN."""
        outcome, pnl, code = settle_paper_trade(
            entry_odds=0.55, direction="YES", current_mid=0.62,  # ~12.7% gross edge
            entry_time=0.0, now_ts=310.0,
            price_below=None, price_above=None,
            time_in_trade_exit_sec=120, time_horizon_sec=300,
            expected_cost_bps=100.0, gas_usd=0.01, position_size=10.0,  # 1% + 0.1% costs
        )
        assert outcome == TradeOutcome.WIN
        assert pnl > 0

    def test_costs_default_to_zero_backward_compat(self):
        """When no cost params passed, behavior matches gross P&L (backward compat)."""
        outcome, pnl, code = _settle(direction="YES", entry_odds=0.55, current_mid=0.55)
        # Zero gross edge with zero costs → pnl_pct == 0 → WIN (edge case: >= 0)
        assert outcome == TradeOutcome.WIN
        assert pnl == pytest.approx(0.0, abs=1e-9)


# ── Serialisation ───────────────────────────────────────────────────────────

class TestPaperPositionSerialization:
    def test_roundtrip_all_fields(self):
        p = _pos(price_below=0.50, price_above=0.60)
        restored = PaperPosition.from_redis_hash(p.to_redis_hash())
        assert restored.entry_odds == pytest.approx(p.entry_odds)
        assert restored.price_below == pytest.approx(p.price_below)
        assert restored.price_above == pytest.approx(p.price_above)
        assert restored.trade_id == p.trade_id

    def test_roundtrip_none_price_levels(self):
        p = _pos(price_below=None, price_above=None)
        restored = PaperPosition.from_redis_hash(p.to_redis_hash())
        assert restored.price_below is None
        assert restored.price_above is None

    def test_roundtrip_decision_ids_present(self):
        """Story 227: decision_ids (JSON array) survives a serialize/deserialize round-trip."""
        p = _pos(decision_ids='["narrative:m1:1717000000000"]')
        h = p.to_redis_hash()
        assert h["decision_ids"] == '["narrative:m1:1717000000000"]'
        restored = PaperPosition.from_redis_hash(h)
        assert restored.decision_ids == '["narrative:m1:1717000000000"]'

    def test_decision_ids_defaults_none_when_absent(self):
        """Backward-compat: a hash without decision_ids must default to None, never KeyError."""
        p = _pos()
        h = p.to_redis_hash()
        assert "decision_ids" not in h  # not serialized when None
        restored = PaperPosition.from_redis_hash(h)
        assert restored.decision_ids is None

    def test_from_redis_hash_missing_decision_ids_no_keyerror(self):
        """An older position hash (pre-227) deserializes without raising."""
        data = _pos().to_redis_hash()
        data.pop("decision_ids", None)  # simulate an older payload
        restored = PaperPosition.from_redis_hash(data)
        assert restored.decision_ids is None


# ── Redis-backed tracker ────────────────────────────────────────────────────

class TestPaperPositionTracker:
    """Requires redis_ops fixture from conftest.py."""

    def test_store_load_roundtrip(self, redis_ops):
        from executor.paper_position_tracker import PaperPositionTracker
        tracker = PaperPositionTracker(redis_ops)
        p = _pos()
        tracker.store(p)
        loaded = tracker.load(p.market_id)
        assert loaded.trade_id == p.trade_id
        assert loaded.entry_odds == pytest.approx(p.entry_odds)

    def test_has_open_true_after_store(self, redis_ops):
        from executor.paper_position_tracker import PaperPositionTracker
        tracker = PaperPositionTracker(redis_ops)
        tracker.store(_pos())
        assert tracker.has_open("m1") is True

    def test_has_open_false_when_absent(self, redis_ops):
        from executor.paper_position_tracker import PaperPositionTracker
        tracker = PaperPositionTracker(redis_ops)
        assert tracker.has_open("m1") is False

    def test_has_open_false_after_clear(self, redis_ops):
        from executor.paper_position_tracker import PaperPositionTracker
        tracker = PaperPositionTracker(redis_ops)
        tracker.store(_pos())
        tracker.clear("m1")
        assert tracker.has_open("m1") is False

    def test_load_none_when_absent(self, redis_ops):
        from executor.paper_position_tracker import PaperPositionTracker
        tracker = PaperPositionTracker(redis_ops)
        assert tracker.load("m1") is None

    def test_store_overwrites_existing(self, redis_ops):
        from executor.paper_position_tracker import PaperPositionTracker
        tracker = PaperPositionTracker(redis_ops)
        tracker.store(_pos(entry_odds=0.55))
        tracker.store(_pos(entry_odds=0.62))
        loaded = tracker.load("m1")
        assert loaded.entry_odds == pytest.approx(0.62)
