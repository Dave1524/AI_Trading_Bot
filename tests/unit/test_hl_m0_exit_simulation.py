"""M0 capstone simulation — a paper trade scales out per a 40/40/20 TP split
with the stop ratcheting SL → breakeven → TP1 and a runner persisting.

Drives the REAL pipeline end-to-end on fakeredis (M0 success criteria):

  TrendContinuationStrategy.on_bar (declares the 40/40/20 + ratchet profile,
  M0.5/M0.4) → publish_signal → HLRiskAgent (stop engine + ladder planner +
  context, M0.1) → hl:risk_approved → HLExecutorAgent paper fill → marks walk
  the ladder: TP1 banks 40% and ratchets the stop to entry, TP2 banks 40% and
  ratchets to TP1 (M0.3), then the 20% runner TRAILS via Chandelier once the
  priced ladder is exhausted (REC 2, 2026-06-15): its stop hangs k_trail·ATR
  below the favorable extreme, tighten-only, banking the run instead of riding to
  time_stop — until a retrace stops it out at the trailed level (exit_reason
  "runner_trail_stop") with whole-trade blended-VWAP accounting on the trade log.

The sim follows the system's OWN plan: ladder prices are read from the
approved pre-trade context (real cost model), never hardcoded.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from agents.hl_executor_agent import HLExecutorAgent
from agents.hl_risk_agent import HLRiskAgent
from config.loader import load_config
from domain.types import Side
from execution.lifecycle import TradeLifecycle
from exits.stop_styles import STOP_STYLE_RATCHET
from pre_trade.context import PreTradeContext
from redis_layer.keys import (
    hl_executor_positions,
    hl_features,
    hl_risk_approved,
    hl_trade_log,
)
from strategy.base import publish_signal
from strategy.trend import TrendContinuationStrategy

from tests.unit.test_hl_executor_tranches import _hl_config, _redis, _risk_config
from tests.unit.test_hl_risk_agent import _strategy_config
from tests.unit.test_hl_strategies import make_features

ENTRY_MARK = 50_000.0
ATR = 100.0


def _strategy_features(**overrides) -> dict:
    """A snapshot that BOTH fires the trend strategy and feeds the risk planners."""
    base = make_features(
        symbol="BTC",
        updated_ts_ms=1_000_000,
        mark_px=ENTRY_MARK,
        oracle_px=ENTRY_MARK,
        atr_1m=ATR,
        adx_1m=30.0,
        ema20_15m=101.0,
        ema9_5m=200.0,
        ema21_5m=190.0,
        l2_imbalance=0.3,
        spread_bps=0.0,
        funding_rate=0.0,
    )
    base.update(overrides)
    return base


def _executor_features(mark: float) -> dict:
    return {
        "updated_ts_ms": 1_000_000,
        "mark_px": mark,
        "oracle_px": mark,
        "atr_1m": ATR,
        "spread_bps": 0.0,
    }


class TestM0ExitSimulation:
    def test_40_40_20_scale_out_with_ratchet_and_runner(self):
        client, ops = _redis()
        global_config = load_config()

        # --- Strategy declares 40/40/20 + manual ratchet (M0.5 contract) -----
        strategy = TrendContinuationStrategy({
            "management_profiles": {
                "hl_trend_continuation": {
                    "stop_style": "ratchet",
                    "tp_split": "40_40_20",
                },
            },
        })
        strategy.on_bar(_strategy_features(ema20_15m=100.0))  # prime regime slope
        signal = strategy.on_bar(_strategy_features())
        assert signal is not None
        assert signal.management_profile is not None
        signal.price = ENTRY_MARK

        # --- Both agents up BEFORE signals flow (matches the live stack; the
        # executor's cold-start backlog-skip would otherwise drop the approval).
        # Phase 0 cap stack: genuinely risk-based sizing yields a ~$30k (1%/3x)
        # notional, so the backstop gates must admit it (the imported fixture still
        # carries the pre-Phase-0 0.05/0.20 caps used by the executor-only tests).
        risk_cfg = {**_risk_config(), "max_position_pct": 3.0, "max_total_exposure_pct": 6.0}
        risk_agent = HLRiskAgent(
            global_config, _hl_config(), client, risk_cfg, _strategy_config()
        )
        risk_agent._initialize()
        executor = HLExecutorAgent(
            global_config, _hl_config(), client, risk_cfg, capital_usd=10_000.0
        )
        executor._initialize()

        # --- Risk approves with the materialized ladder (M0.1/M0.4) ----------
        ops.string_set(hl_features("BTC"), json.dumps(_strategy_features()), ttl=None)
        publish_signal(ops, signal)
        risk_agent.run_cycle()

        entries = ops.stream_range(hl_risk_approved("BTC"), start="-", end="+")
        assert len(entries) == 1
        ctx = PreTradeContext.from_json(entries[0][1]["pre_trade_context"])
        assert ctx.exit_rules.tranche_mode is True
        assert ctx.exit_rules.stop_style == STOP_STYLE_RATCHET
        assert ctx.exit_rules.partials == pytest.approx([0.40, 0.40])
        tp1, tp2 = ctx.exit_rules.targets
        initial_stop = ctx.stop_loss
        assert initial_stop > 0
        assert ENTRY_MARK < tp1 < tp2  # the system's own plan drives the sim

        # --- Executor fills the entry (paper) --------------------------------
        executor.run_cycle()

        pos = executor._open_positions["BTC"]
        size0 = pos.initial_size
        entry_px = pos.entry_px
        trade_id = pos.trade_id
        assert pos.side == Side.LONG
        assert pos.stop_loss_px == pytest.approx(initial_stop)  # SL rung 0
        assert pos.tp_targets_px == pytest.approx([tp1, tp2])
        assert pos.stop_style == STOP_STYLE_RATCHET

        def cycle_at(mark: float) -> None:
            ops.string_set(hl_features("BTC"), json.dumps(_executor_features(mark)), ttl=None)
            executor.run_cycle()

        # --- TP1: bank 40%, stop ratchets SL -> breakeven (entry) ------------
        cycle_at(tp1)
        pos = executor._open_positions["BTC"]
        assert pos.tranches_filled == 1
        assert pos.size == pytest.approx(0.6 * size0)
        assert pos.stop_loss_px == pytest.approx(entry_px)  # risk-free trade
        assert pos.lifecycle == TradeLifecycle.ACTIVE       # ratchet never TRAILs
        assert executor._realized_pnl_usd == pytest.approx(0.4 * size0 * (tp1 - entry_px))

        # --- TP2: bank 40%, stop ratchets breakeven -> TP1 --------------------
        cycle_at(tp2)
        pos = executor._open_positions["BTC"]
        assert pos.tranches_filled == 2
        assert pos.size == pytest.approx(0.2 * size0)       # the runner
        assert pos.stop_loss_px == pytest.approx(tp1)
        banked = 0.4 * size0 * (tp1 - entry_px) + 0.4 * size0 * (tp2 - entry_px)
        assert executor._realized_pnl_usd == pytest.approx(banked)

        # --- Runner TRAILS via Chandelier once the ladder is exhausted (REC 2) -
        # k_trail=3, atr=100 -> the stop hangs 300 below the favorable extreme,
        # tighten-only. (At TP2 the chandelier (tp2-300) was still below the
        # ratcheted TP1 stop, so the trail only starts biting above TP2.)
        trail_gap = 3.0 * ATR
        for mark, peak in ((tp2 + 300, tp2 + 300), (tp2 + 800, tp2 + 800), (tp2 + 1500, tp2 + 1500)):
            cycle_at(mark)
            pos = executor._open_positions["BTC"]
            assert pos.size == pytest.approx(0.2 * size0)
            assert pos.stop_loss_px == pytest.approx(peak - trail_gap)  # trails up
            assert pos.runner_trailing is True

        trailed_stop = (tp2 + 1500) - trail_gap  # highest peak so far, less the gap

        # A pullback that stays above the trailed stop must not widen it (tighten-only).
        cycle_at(trailed_stop + 50.0)
        assert executor._open_positions["BTC"].stop_loss_px == pytest.approx(trailed_stop)

        # Published state carries the ladder + the trailing flag for the terminal.
        published = json.loads(ops.string_get(hl_executor_positions()))["BTC"]
        assert published["tranches_filled"] == 2
        assert published["runner_fraction"] == pytest.approx(0.20)
        assert published["stop_style"] == STOP_STYLE_RATCHET
        assert published["runner_trailing"] is True

        # --- Retrace through the trailed stop: the runner exits via the trail --
        cycle_at(trailed_stop - 1.0)
        assert "BTC" not in executor._open_positions

        log = ops.hash_get(hl_trade_log(trade_id))
        assert log["exit_reason"] == "runner_trail_stop"  # banked the run, not given back
        vwap = (0.4 * size0 * tp1 + 0.4 * size0 * tp2 + 0.2 * size0 * trailed_stop) / size0
        assert float(log["exit_vwap_px"]) == pytest.approx(vwap)
        r_dist = entry_px - initial_stop
        assert float(log["realized_r"]) == pytest.approx((vwap - entry_px) / r_dist, abs=1e-3)
        total = banked + 0.2 * size0 * (trailed_stop - entry_px)
        assert executor._realized_pnl_usd == pytest.approx(total)
        assert total > banked  # REC 2: the runner banked MORE than parking at TP1
