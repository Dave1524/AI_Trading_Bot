"""M0.2 — runner ("loper") tranche: the unpriced remainder of a TP split is
exempt from the ladder and rides the trailing/stop logic.

Guarantees locked here: never auto-closed past TP2 no matter how far price
runs; still a fully managed position (trail advances on it, time stop applies,
manual partials compose); final exit accounts at the blended VWAP.

Same round numbers as test_hl_executor_tranches: entry 50_000, 1R = 150,
d₁ = 300 → TP1 50_300, TP2 50_600 (40/40/20 → 0.004/0.004/0.002 runner).
"""

from __future__ import annotations

import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from redis_layer.keys import hl_features, hl_trade_log

from tests.unit.test_hl_executor_tranches import (  # reuse the M0.1 drive helpers
    ENTRY,
    R_DIST,
    SIZE,
    TP1,
    TP2,
    TP_SPLIT_PRESETS,
    _agent,
    _cycle_at,
    _feat,
    _open_long,
    _redis,
)


class TestRunnerPersists:
    def setup_method(self):
        self.client, self.ops = _redis()
        self.agent = _agent(self.client)
        self.agent._initialize()

    def _run_to_runner(self, preset: str = "40_40_20"):
        _open_long(self.ops, self.agent, TP_SPLIT_PRESETS[preset])
        _cycle_at(self.ops, self.agent, TP1)
        _cycle_at(self.ops, self.agent, TP2)
        return self.agent._open_positions["BTC"]

    def test_runner_never_auto_closed_past_tp2(self):
        pos = self._run_to_runner()
        assert pos.size == pytest.approx(0.002)
        realized_after_ladder = self.agent._realized_pnl_usd

        for _ in range(5):  # price parks far beyond TP2 — the ladder must stay silent
            _cycle_at(self.ops, self.agent, 52_000.0)
            assert "BTC" in self.agent._open_positions

        pos = self.agent._open_positions["BTC"]
        assert pos.size == pytest.approx(0.002)
        assert pos.tranches_filled == 2
        assert pos.target_px == 0.0
        assert self.agent._realized_pnl_usd == pytest.approx(realized_after_ladder)

    def test_runner_rides_trail_and_exits_on_trailed_stop(self):
        pos = self._run_to_runner()
        trade_id = pos.trade_id

        _cycle_at(self.ops, self.agent, 52_000.0)  # peak 52_000 → Chandelier 51_700
        pos = self.agent._open_positions["BTC"]
        assert pos.stop_loss_px == pytest.approx(51_700.0)

        _cycle_at(self.ops, self.agent, 51_600.0)  # cross the trailed stop

        assert "BTC" not in self.agent._open_positions
        log = self.ops.hash_get(hl_trade_log(trade_id))
        vwap = (0.004 * TP1 + 0.004 * TP2 + 0.002 * 51_700.0) / SIZE
        assert float(log["exit_vwap_px"]) == pytest.approx(vwap)
        assert float(log["realized_r"]) == pytest.approx((vwap - ENTRY) / R_DIST, abs=1e-3)

    def test_time_stop_still_closes_a_runner(self):
        # Pin the horizon locally: shipped config disables the time stop (0), but
        # the mechanism must keep working for anyone who re-enables it. 60 bars of
        # the position's 1m clock = the old 3600 s horizon.
        self.agent._time_stop_bars = 60
        pos = self._run_to_runner()
        trade_id = pos.trade_id
        pos.filled_ts = time.time() - (3600.0 + 60)

        # Park BETWEEN the breakeven stop and TP2 so only the time stop can fire.
        _cycle_at(self.ops, self.agent, 50_500.0)

        assert "BTC" not in self.agent._open_positions
        assert self.ops.hash_get(hl_trade_log(trade_id))["exit_reason"] == "time_stop"

    def test_manual_partial_close_composes_with_runner(self):
        self._run_to_runner()
        assert self.agent.partial_close("BTC", 0.5)
        pos = self.agent._open_positions["BTC"]
        assert pos.size == pytest.approx(0.001)
        # The split scheme itself is untouched — runner fraction is of INITIAL size.
        assert self.agent._runner_fraction(pos) == pytest.approx(0.20)

    def test_5x20_runner_persists_after_all_four_rungs(self):
        _open_long(self.ops, self.agent, TP_SPLIT_PRESETS["5x20"])
        _cycle_at(self.ops, self.agent, 51_300.0)  # gaps through TP1..TP4

        pos = self.agent._open_positions["BTC"]
        assert pos.tranches_filled == 4
        assert pos.size == pytest.approx(0.002)
        # 20% banked at each of +300/+600/+900/+1200.
        assert self.agent._realized_pnl_usd == pytest.approx(
            0.002 * (300.0 + 600.0 + 900.0 + 1200.0)
        )

    def test_30_30_40_runner_is_forty_pct_of_initial(self):
        pos = self._run_to_runner(preset="30_30_40")
        assert pos.size == pytest.approx(0.004)
        assert self.agent._runner_fraction(pos) == pytest.approx(0.40)


class TestRunnerReversalAccounting:
    def test_reversal_close_blends_runner_exit(self):
        client, ops = _redis()
        agent = _agent(client)
        agent._initialize()
        pos = _open_long(ops, agent, TP_SPLIT_PRESETS["40_40_20"])
        trade_id = pos.trade_id
        _cycle_at(ops, agent, TP1)

        # An opposite-side approval would normally reverse; drive the close core
        # directly (the churn guard's min_hold window is orthogonal to this story).
        agent._close_existing_for_reversal("BTC", 50_200.0)

        log = ops.hash_get(hl_trade_log(trade_id))
        assert log["exit_reason"] == "reversal_signal"
        vwap = (0.004 * TP1 + 0.006 * 50_200.0) / SIZE
        assert float(log["exit_vwap_px"]) == pytest.approx(vwap)
