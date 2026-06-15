"""Tests for the paper maker-fill model.

A resting post-only limit fills only when the mark crosses it (adverse selection)
within the configured wait window; else it cancels unfilled (missed fill).

Fill condition:
  LONG limit at bid_px: fills when mark_px <= limit_px (price fell to our bid)
  SHORT limit at ask_px: fills when mark_px >= limit_px (price rose to our ask)

Boundary: mark_px == limit_px → filled.
Expired: placed_at + max_wait_sec < now → unfilled regardless of mark.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from domain.types import Side
from execution.paper_sim import Order, check_maker_fill


_LIMIT_PX = 50_000.0
_NOW = 1_000_000.0
_MAX_WAIT = 30.0
_PLACED_AT = _NOW - 5.0   # 5 seconds ago — within max_wait


def _order(side: Side) -> Order:
    return Order(market="BTC", side=side, size=0.01)


class TestMakerFillLong:
    """LONG limit at bid_px: fill when mark falls to/below limit."""

    def test_mark_below_limit_fills(self):
        result = check_maker_fill(
            order=_order(Side.LONG),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX - 10.0,  # fell below → fill
            placed_at=_PLACED_AT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is True
        assert result.avg_px == _LIMIT_PX
        assert result.liquidity_role == "maker"
        assert result.reject_reason is None

    def test_mark_at_limit_fills(self):
        # Boundary: touch == fill
        result = check_maker_fill(
            order=_order(Side.LONG),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX,
            placed_at=_PLACED_AT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is True

    def test_mark_above_limit_no_fill(self):
        # Price went UP (signal correct) → maker never fills
        result = check_maker_fill(
            order=_order(Side.LONG),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX + 50.0,
            placed_at=_PLACED_AT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is False
        assert result.avg_px is None

    def test_expired_order_no_fill(self):
        # max_wait elapsed → cancel regardless of mark crossing
        result = check_maker_fill(
            order=_order(Side.LONG),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX - 10.0,  # would fill if not expired
            placed_at=_NOW - _MAX_WAIT - 1.0,  # expired
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is False
        assert result.reject_reason == "maker_expired"


class TestMakerFillShort:
    """SHORT limit at ask_px: fill when mark rises to/above limit."""

    def test_mark_above_limit_fills(self):
        result = check_maker_fill(
            order=_order(Side.SHORT),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX + 10.0,
            placed_at=_PLACED_AT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is True
        assert result.avg_px == _LIMIT_PX
        assert result.liquidity_role == "maker"

    def test_mark_at_limit_fills(self):
        result = check_maker_fill(
            order=_order(Side.SHORT),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX,
            placed_at=_PLACED_AT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is True

    def test_mark_below_limit_no_fill(self):
        # Price went DOWN (signal correct) → maker never fills
        result = check_maker_fill(
            order=_order(Side.SHORT),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX - 50.0,
            placed_at=_PLACED_AT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is False

    def test_expired_order_no_fill(self):
        result = check_maker_fill(
            order=_order(Side.SHORT),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX + 10.0,  # would fill if not expired
            placed_at=_NOW - _MAX_WAIT - 1.0,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is False
        assert result.reject_reason == "maker_expired"


class TestMakerFillEdgeCases:
    def test_filled_size_equals_order_size(self):
        result = check_maker_fill(
            order=_order(Side.LONG),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX - 1.0,
            placed_at=_PLACED_AT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled_size == _order(Side.LONG).size

    def test_unfilled_has_no_slippage(self):
        result = check_maker_fill(
            order=_order(Side.LONG),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX + 50.0,
            placed_at=_PLACED_AT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is False
        assert result.slippage_bps is None

    def test_exactly_at_expiry_boundary_no_fill(self):
        # (now - placed_at) == max_wait_sec exactly → expired
        result = check_maker_fill(
            order=_order(Side.LONG),
            limit_px=_LIMIT_PX,
            mark_px=_LIMIT_PX - 1.0,
            placed_at=_NOW - _MAX_WAIT,
            max_wait_sec=_MAX_WAIT,
            now=_NOW,
        )
        assert result.filled is False
