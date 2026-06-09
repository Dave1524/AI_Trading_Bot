"""Unit tests for PaperSim stop/TP trigger simulation (SPEC-009 S8.1, Story 06).

The order ``side`` is the CLOSING side: a stop/TP on a LONG position is a SHORT
order; on a SHORT position it is a LONG order.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from domain import Side
from execution.paper_sim import Order, PaperSim


def _sim() -> PaperSim:
    return PaperSim()


class TestPaperSimTriggers:
    def test_sl_long_position_fires_when_mark_below_trigger(self):
        order = Order("BTC", Side.SHORT, 0.01, trigger_px=97_500.0, tpsl="sl", is_market=True)
        r = _sim().fill(order, {}, oracle_px=97_400.0, mid_px=97_400.0, mark_px_for_trigger=97_400.0)
        assert r.trigger_fired is True
        assert r.filled is True
        assert r.avg_px == 97_500.0
        assert r.filled_size == 0.01

    def test_sl_long_position_no_fire_when_mark_above_trigger(self):
        order = Order("BTC", Side.SHORT, 0.01, trigger_px=97_500.0, tpsl="sl", is_market=True)
        r = _sim().fill(order, {}, oracle_px=97_600.0, mid_px=97_600.0, mark_px_for_trigger=97_600.0)
        assert r.trigger_fired is False
        assert r.filled is False
        assert r.avg_px is None

    def test_tp_long_position_fires_when_mark_above_trigger(self):
        order = Order("BTC", Side.SHORT, 0.01, trigger_px=98_000.0, tpsl="tp", is_market=True)
        r = _sim().fill(order, {}, oracle_px=98_100.0, mid_px=98_100.0, mark_px_for_trigger=98_100.0)
        assert r.trigger_fired is True
        assert r.avg_px == 98_000.0

    def test_sl_short_position_fires_when_mark_above_trigger(self):
        order = Order("BTC", Side.LONG, 0.01, trigger_px=98_500.0, tpsl="sl", is_market=True)
        r = _sim().fill(order, {}, oracle_px=98_600.0, mid_px=98_600.0, mark_px_for_trigger=98_600.0)
        assert r.trigger_fired is True
        assert r.avg_px == 98_500.0

    def test_tp_short_position_fires_when_mark_below_trigger(self):
        order = Order("BTC", Side.LONG, 0.01, trigger_px=97_000.0, tpsl="tp", is_market=True)
        r = _sim().fill(order, {}, oracle_px=96_900.0, mid_px=96_900.0, mark_px_for_trigger=96_900.0)
        assert r.trigger_fired is True
        assert r.avg_px == 97_000.0

    def test_no_mark_px_does_not_fire(self):
        order = Order("BTC", Side.SHORT, 0.01, trigger_px=97_500.0, tpsl="sl")
        r = _sim().fill(order, {}, oracle_px=97_400.0, mid_px=97_400.0, mark_px_for_trigger=None)
        assert r.trigger_fired is False
        assert r.filled is False

    def test_ioc_fill_unchanged_no_trigger_fields(self):
        order = Order("BTC", Side.LONG, 0.01)
        l2 = {"asks": [[50_000.0, 1.0]], "bids": [[49_990.0, 1.0]]}
        r = _sim().fill(order, l2, oracle_px=50_000.0, mid_px=50_000.0)
        assert r.trigger_fired is False
        assert r.filled is True
        assert r.avg_px == 50_000.0
