"""Unit tests for HL-PR-13: Paper Execution Simulator."""
from __future__ import annotations

import math
import time

import pytest

from execution.errors import HLError, RetryableError, RejectError, RiskStopError
from execution.validate import PreTradeValidator
from execution.paper_sim import Order, PaperSimConfig, PaperFillResult, PaperSim
from domain import Side
from venues.hyperliquid.meta import AssetConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_asset(lot_size: float = 0.001, tick_size: float = 0.01) -> AssetConfig:
    decimals = round(-math.log10(lot_size))
    return AssetConfig(
        symbol="BTC",
        asset_id=0,
        tick_size=tick_size,
        lot_size=lot_size,
        decimals=decimals,
        min_notional=10.0,
    )


def _l2(asks: list, bids: list) -> dict:
    return {"exchange_ts": 1000, "market": "BTC", "asks": asks, "bids": bids}


MID = 95_000.0


# ---------------------------------------------------------------------------
# Error hierarchy (AC-7 via test 12)
# ---------------------------------------------------------------------------

def test_errors_hierarchy():
    assert issubclass(RetryableError, HLError)
    assert issubclass(RejectError, HLError)
    assert issubclass(RiskStopError, HLError)

    err = RejectError("min_notional")
    assert err.reason == "min_notional"
    assert isinstance(err, HLError)
    assert isinstance(err, Exception)


# ---------------------------------------------------------------------------
# PreTradeValidator (tests 9-11)
# ---------------------------------------------------------------------------

def test_validator_check_min_notional():
    meta = _make_asset()
    v = PreTradeValidator(meta)
    # min_notional on meta = 10.0
    # 0.0001 * 100_000 = $10.0  → exactly at boundary → True
    assert v.check_min_notional(0.0001, 100_000.0) is True
    # 0.00009 * 100_000 = $9.0 → below → False
    assert v.check_min_notional(0.00009, 100_000.0) is False
    # 0.001 * 100_000 = $100.0 → True
    assert v.check_min_notional(0.001, 100_000.0) is True


def test_validator_check_oracle_distance():
    meta = _make_asset()
    v = PreTradeValidator(meta)
    # 102_001 vs 100_000: distance = 2001/100000*10000 = 200.1 bps → False (> 200)
    assert v.check_oracle_distance(102_001.0, 100_000.0, max_bps=200.0) is False
    # 101_999 vs 100_000: distance = 1999/100000*10000 = 199.9 bps → True (≤ 200)
    assert v.check_oracle_distance(101_999.0, 100_000.0, max_bps=200.0) is True
    # exactly 200 bps → True (≤)
    assert v.check_oracle_distance(102_000.0, 100_000.0, max_bps=200.0) is True


def test_validator_check_tick_lot():
    meta = _make_asset(lot_size=0.001, tick_size=0.01)
    v = PreTradeValidator(meta)
    # size multiples of lot_size=0.001
    assert v.check_tick_lot(0.003, 95_000.00) is True
    assert v.check_tick_lot(0.0035, 95_000.00) is False
    # price multiples of tick_size=0.01
    assert v.check_tick_lot(0.001, 95_000.01) is True
    assert v.check_tick_lot(0.001, 95_000.005) is False


# ---------------------------------------------------------------------------
# PaperSim fill scenarios (tests 1-8)
# ---------------------------------------------------------------------------

class TestPaperSimFillLong:
    def test_full_fill_long(self):
        """5 ask levels totalling 2.0 BTC; order for 1.0 BTC LONG → full fill."""
        asks = [
            [95_001.0, 0.2],
            [95_002.0, 0.3],
            [95_003.0, 0.5],
            [95_004.0, 0.5],
            [95_005.0, 0.5],
        ]
        snap = _l2(asks=asks, bids=[[94_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=MID, mid_px=MID)

        assert result.filled is True
        assert math.isclose(result.filled_size, 1.0, rel_tol=1e-9)
        assert result.avg_px is not None
        assert result.avg_px >= asks[0][0]
        assert result.slippage_bps is not None
        assert result.slippage_bps > 0
        assert result.reject_reason is None

    def test_partial_fill_long(self):
        """Asks total 0.5 BTC; order for 1.0 BTC → partial fill."""
        asks = [[95_001.0, 0.2], [95_002.0, 0.3]]
        snap = _l2(asks=asks, bids=[[94_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=MID, mid_px=MID)

        assert result.filled is False
        assert math.isclose(result.filled_size, 0.5, rel_tol=1e-9)
        assert result.avg_px is not None
        assert result.slippage_bps is not None
        assert result.reject_reason is None

    def test_empty_book_long(self):
        """No asks → unfilled (not a reject)."""
        snap = _l2(asks=[], bids=[[94_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=MID, mid_px=MID)

        assert result.filled is False
        assert result.filled_size == 0.0
        assert result.avg_px is None
        assert result.slippage_bps is None
        assert result.reject_reason is None

    def test_slippage_long_positive(self):
        """3-level book; fill crosses all levels → avg_fill_px > mid → slippage_bps > 0."""
        asks = [[95_001.0, 0.3], [95_002.0, 0.3], [95_003.0, 0.4]]
        snap = _l2(asks=asks, bids=[[94_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=MID, mid_px=MID)

        assert result.filled is True
        assert result.avg_px is not None
        assert result.avg_px > MID
        assert result.slippage_bps is not None
        assert result.slippage_bps > 0


class TestPaperSimFillShort:
    def test_full_fill_short(self):
        """5 bid levels totalling 2.0 BTC; order for 1.0 BTC SHORT → full fill."""
        bids = [
            [94_999.0, 0.2],
            [94_998.0, 0.3],
            [94_997.0, 0.5],
            [94_996.0, 0.5],
            [94_995.0, 0.5],
        ]
        snap = _l2(asks=[[95_001.0, 5.0]], bids=bids)
        order = Order(market="BTC", side=Side.SHORT, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=MID, mid_px=MID)

        assert result.filled is True
        assert math.isclose(result.filled_size, 1.0, rel_tol=1e-9)
        assert result.avg_px is not None
        assert result.avg_px <= bids[0][0]
        assert result.slippage_bps is not None
        assert result.slippage_bps > 0
        assert result.reject_reason is None

    def test_slippage_short_positive(self):
        """Sweep bids: avg_fill_px < mid_px; side_sign=-1 → slippage_bps > 0."""
        bids = [[94_999.0, 0.3], [94_998.0, 0.3], [94_997.0, 0.4]]
        snap = _l2(asks=[[95_001.0, 5.0]], bids=bids)
        order = Order(market="BTC", side=Side.SHORT, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=MID, mid_px=MID)

        assert result.filled is True
        assert result.avg_px is not None
        assert result.avg_px < MID
        assert result.slippage_bps is not None
        assert result.slippage_bps > 0

    def test_empty_book_short(self):
        """No bids → unfilled (not a reject)."""
        snap = _l2(asks=[[95_001.0, 5.0]], bids=[])
        order = Order(market="BTC", side=Side.SHORT, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=MID, mid_px=MID)

        assert result.filled is False
        assert result.filled_size == 0.0
        assert result.avg_px is None
        assert result.slippage_bps is None
        assert result.reject_reason is None


class TestPaperSimRejections:
    def test_reject_min_notional(self):
        """Size * mid_px = 0.0000999 * 100_000 = $9.99 < $10 → reject."""
        snap = _l2(asks=[[100_001.0, 5.0]], bids=[[99_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=0.0000999)
        result = PaperSim().fill(order, snap, oracle_px=100_000.0, mid_px=100_000.0)

        assert result.reject_reason == "min_notional"
        assert result.filled is False
        assert result.filled_size == 0.0
        assert result.avg_px is None
        assert result.slippage_bps is None

    def test_reject_oracle_distance(self):
        """Best ask = 102_001.0, oracle = 100_000.0 → 200.1 bps > 200 → reject."""
        snap = _l2(asks=[[102_001.0, 5.0]], bids=[[94_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=0.01)
        result = PaperSim().fill(order, snap, oracle_px=100_000.0, mid_px=100_000.0)

        assert result.reject_reason == "oracle_distance"
        assert result.filled is False
        assert result.filled_size == 0.0
        assert result.avg_px is None
        assert result.slippage_bps is None

    def test_oracle_distance_exactly_at_boundary_passes(self):
        """Best ask = 102_000.0 → exactly 200 bps → no reject."""
        snap = _l2(asks=[[102_000.0, 5.0]], bids=[[94_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=0.01)
        result = PaperSim().fill(order, snap, oracle_px=100_000.0, mid_px=100_000.0)

        assert result.reject_reason is None

    def test_reject_oracle_short(self):
        """Best bid far below oracle for a SHORT → reject."""
        snap = _l2(asks=[[95_001.0, 5.0]], bids=[[92_999.0, 5.0]])
        order = Order(market="BTC", side=Side.SHORT, size=0.01)
        # oracle = 95_000; best bid = 92_999 → dist = 2001/95000*10000 ≈ 210.6 bps → reject
        result = PaperSim().fill(order, snap, oracle_px=95_000.0, mid_px=95_000.0)

        assert result.reject_reason == "oracle_distance"


class TestPaperSimLatency:
    def test_latency_sleep(self):
        """latency_ms=50 injects ~50ms delay."""
        asks = [[95_001.0, 5.0]]
        snap = _l2(asks=asks, bids=[[94_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=0.01)
        cfg = PaperSimConfig(latency_ms=50.0)

        t0 = time.perf_counter()
        PaperSim(cfg).fill(order, snap, oracle_px=MID, mid_px=MID)
        elapsed = time.perf_counter() - t0

        assert elapsed >= 0.04  # 50ms with tolerance for slow CI

    def test_no_latency_by_default(self):
        """Default config has latency_ms=0 — fill completes quickly."""
        asks = [[95_001.0, 5.0]]
        snap = _l2(asks=asks, bids=[[94_999.0, 5.0]])
        order = Order(market="BTC", side=Side.LONG, size=0.01)

        t0 = time.perf_counter()
        PaperSim().fill(order, snap, oracle_px=MID, mid_px=MID)
        elapsed = time.perf_counter() - t0

        assert elapsed < 0.5  # should complete well under 500ms


class TestPaperSimSlippageFormula:
    def test_slippage_formula_long(self):
        """Verify exact slippage_bps formula for LONG."""
        asks = [[95_100.0, 1.0]]  # single level
        snap = _l2(asks=asks, bids=[[94_900.0, 5.0]])
        mid = 95_000.0
        order = Order(market="BTC", side=Side.LONG, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=mid, mid_px=mid)

        # avg_fill_px = 95_100.0, side_sign = 1
        expected_slippage = (95_100.0 - 95_000.0) / 95_000.0 * 10_000 * 1
        assert result.avg_px is not None
        assert math.isclose(result.avg_px, 95_100.0, rel_tol=1e-9)
        assert result.slippage_bps is not None
        assert math.isclose(result.slippage_bps, expected_slippage, rel_tol=1e-6)

    def test_slippage_formula_short(self):
        """Verify exact slippage_bps formula for SHORT."""
        bids = [[94_900.0, 1.0]]  # single level
        snap = _l2(asks=[[95_100.0, 5.0]], bids=bids)
        mid = 95_000.0
        order = Order(market="BTC", side=Side.SHORT, size=1.0)
        result = PaperSim().fill(order, snap, oracle_px=mid, mid_px=mid)

        # avg_fill_px = 94_900.0, side_sign = -1
        expected_slippage = (94_900.0 - 95_000.0) / 95_000.0 * 10_000 * (-1)
        assert result.avg_px is not None
        assert math.isclose(result.avg_px, 94_900.0, rel_tol=1e-9)
        assert result.slippage_bps is not None
        assert math.isclose(result.slippage_bps, expected_slippage, rel_tol=1e-6)
        assert result.slippage_bps > 0  # adverse = positive
