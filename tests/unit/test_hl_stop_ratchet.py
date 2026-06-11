"""M0.3 — stop ratchet state machine + restart survival.

Ratchet (stop_style="ratchet"): the stop moves ONLY on tranche fills — TP1 fill
→ entry, TPk fill → TP(k−1) — tighten-only, no MFE-breakeven, no Chandelier
trail (manual ratchet per DoopieCash). A stop-out after ≥1 filled tranche is a
profit-protective "ratchet_stop" and never feeds the anomalous-stop-hit
monitor. Tranche + ratchet state survives an executor restart via
hl:executor:positions rehydration.

Round numbers as in test_hl_executor_tranches: entry 50_000, 1R = 150,
TP1 50_300, TP2 50_600.
"""

from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

from execution.lifecycle import TradeLifecycle
from exits.stop_styles import STOP_STYLE_RATCHET
from exits.tp_split_policy import TP_SPLIT_PRESETS, TPSplitPolicy
from pre_trade import build_context_from_signal
from redis_layer.keys import (
    hl_executor_positions,
    hl_features,
    hl_monitoring_metrics,
    hl_risk_approved,
    hl_trade_log,
)

from tests.unit.test_hl_executor_tranches import (
    ENTRY,
    R_DIST,
    SIZE,
    STOP,
    TP1,
    TP2,
    _agent,
    _cycle_at,
    _feat,
    _ladder_plan,
    _redis,
)


def _ratchet_payload(tp_split: TPSplitPolicy, ts: str = "1000") -> dict[str, str]:
    stop_plan, target_plan = _ladder_plan(tp_split)
    ctx = build_context_from_signal(
        "BTC", "ratchet_test", "LONG", 0.65, int(ts), _feat(),
        stop_plan=stop_plan, target_plan=target_plan,
    )
    ctx.exit_rules.stop_style = STOP_STYLE_RATCHET  # M0.5 wires this via the profile
    return {
        "symbol": "BTC",
        "side": "LONG",
        "size": str(SIZE),
        "confidence": "0.65",
        "setup_id": "ratchet_test",
        "exchange_ts": ts,
        "price": str(ENTRY),
        "pre_trade_score": "0.55",
        "pre_trade_context": ctx.to_json(),
    }


def _open_ratchet_long(ops, agent, tp_split: TPSplitPolicy, ts: str = "1000"):
    ops.string_set(hl_features("BTC"), json.dumps(_feat()), ttl=None)
    ops.stream_add(hl_risk_approved("BTC"), _ratchet_payload(tp_split, ts=ts), maxlen=1000)
    agent.run_cycle()
    return agent._open_positions["BTC"]


class TestRatchetRungs:
    def setup_method(self):
        self.client, self.ops = _redis()
        self.agent = _agent(self.client)
        self.agent._initialize()

    def test_tp1_fill_ratchets_stop_to_entry_exactly(self):
        pos = _open_ratchet_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        assert pos.stop_style == STOP_STYLE_RATCHET

        _cycle_at(self.ops, self.agent, TP1)

        pos = self.agent._open_positions["BTC"]
        assert pos.tranches_filled == 1
        assert pos.stop_loss_px == pytest.approx(ENTRY)  # exactly entry, no ATR buffer
        assert pos.lifecycle == TradeLifecycle.ACTIVE    # never TRAILING under ratchet

    def test_tp2_fill_ratchets_stop_to_tp1(self):
        _open_ratchet_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(self.ops, self.agent, TP1)
        _cycle_at(self.ops, self.agent, TP2)

        pos = self.agent._open_positions["BTC"]
        assert pos.tranches_filled == 2
        assert pos.stop_loss_px == pytest.approx(TP1)
        assert pos.size == pytest.approx(0.002)  # runner rides with stop at TP1

    def test_no_trail_between_fills(self):
        _open_ratchet_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(self.ops, self.agent, TP1)

        # Price grinds up below TP2 — under trail style the Chandelier would lift
        # the stop; under ratchet it must stay parked at entry.
        for mark in (50_400.0, 50_500.0, 50_590.0):
            _cycle_at(self.ops, self.agent, mark)
            assert self.agent._open_positions["BTC"].stop_loss_px == pytest.approx(ENTRY)

    def test_ratchet_is_tighten_only(self):
        _open_ratchet_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        _cycle_at(self.ops, self.agent, TP1)
        pos = self.agent._open_positions["BTC"]
        pos.stop_loss_px = 50_400.0  # operator tightened above the TP1 rung

        _cycle_at(self.ops, self.agent, TP2)  # rung candidate TP1=50_300 is looser

        assert self.agent._open_positions["BTC"].stop_loss_px == pytest.approx(50_400.0)

    def test_5x20_generalizes_to_higher_rungs(self):
        _open_ratchet_long(self.ops, self.agent, TP_SPLIT_PRESETS["5x20"])
        _cycle_at(self.ops, self.agent, 50_900.0)  # gaps through TP1..TP3

        pos = self.agent._open_positions["BTC"]
        assert pos.tranches_filled == 3
        assert pos.stop_loss_px == pytest.approx(50_600.0)  # TP2 after TP3 filled

        _cycle_at(self.ops, self.agent, 51_200.0)  # TP4 fills
        pos = self.agent._open_positions["BTC"]
        assert pos.stop_loss_px == pytest.approx(50_900.0)  # TP3


class TestRatchetStopAttribution:
    def setup_method(self):
        self.client, self.ops = _redis()
        self.agent = _agent(self.client)
        self.agent._initialize()

    def test_stop_out_after_tp1_is_ratchet_stop_and_skips_monitor(self):
        pos = _open_ratchet_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        trade_id = pos.trade_id
        _cycle_at(self.ops, self.agent, TP1)       # stop ratchets to entry
        _cycle_at(self.ops, self.agent, ENTRY - 50.0)  # cross the ratcheted stop

        assert "BTC" not in self.agent._open_positions
        log = self.ops.hash_get(hl_trade_log(trade_id))
        assert log["exit_reason"] == "ratchet_stop"
        vwap = (0.004 * TP1 + 0.006 * ENTRY) / SIZE
        assert float(log["realized_r"]) == pytest.approx((vwap - ENTRY) / R_DIST, abs=1e-3)
        # Profit-protective exit: the anomalous-stop-hit monitor must stay silent.
        metrics = self.ops.hash_get(hl_monitoring_metrics())
        assert "stop_hits_window:BTC" not in metrics
        assert not self.agent._kill_switch.is_active()

    def test_rung0_stop_out_is_genuine_stop_hit(self):
        pos = _open_ratchet_long(self.ops, self.agent, TP_SPLIT_PRESETS["40_40_20"])
        trade_id = pos.trade_id
        _cycle_at(self.ops, self.agent, pos.stop_loss_px - 10.0)

        assert "BTC" not in self.agent._open_positions
        assert self.ops.hash_get(hl_trade_log(trade_id))["exit_reason"] == "stop_hit"
        metrics = self.ops.hash_get(hl_monitoring_metrics())
        assert metrics.get("stop_hits_window:BTC") == "1"


class TestRestartSurvival:
    def setup_method(self):
        self.client, self.ops = _redis()
        self.agent_a = _agent(self.client)
        self.agent_a._initialize()

    def test_rehydrate_restores_ratchet_and_tranche_state(self):
        pos_a = _open_ratchet_long(self.ops, self.agent_a, TP_SPLIT_PRESETS["40_40_20"])
        trade_id = pos_a.trade_id
        _cycle_at(self.ops, self.agent_a, TP1)  # tranche 1 banked, stop at entry

        agent_b = _agent(self.client)  # fresh process, same Redis
        agent_b._initialize()

        pos_b = agent_b._open_positions["BTC"]
        assert pos_b.trade_id == trade_id
        assert pos_b.size == pytest.approx(0.006)
        assert pos_b.initial_size == pytest.approx(SIZE)
        assert pos_b.stop_loss_px == pytest.approx(ENTRY)
        assert pos_b.stop_style == STOP_STYLE_RATCHET
        assert pos_b.tranches_filled == 1
        assert pos_b.tp_targets_px == pytest.approx([TP1, TP2])
        assert pos_b.setup_id == "ratchet_test"

        # The restarted executor keeps managing the trade: TP2 ratchets to TP1...
        _cycle_at(self.ops, agent_b, TP2)
        pos_b = agent_b._open_positions["BTC"]
        assert pos_b.stop_loss_px == pytest.approx(TP1)
        assert pos_b.size == pytest.approx(0.002)

        # ...and the final close still blends the VWAP across the restart.
        _cycle_at(self.ops, agent_b, TP1)  # runner stops out at the TP1 rung
        log = self.ops.hash_get(hl_trade_log(trade_id))
        assert log["exit_reason"] == "ratchet_stop"
        vwap = (0.004 * TP1 + 0.004 * TP2 + 0.002 * TP1) / SIZE
        assert float(log["exit_vwap_px"]) == pytest.approx(vwap)

    def test_rehydrate_seeds_journal_excursions(self):
        """Pre-restart MAE/MFE survive the restart: the published payload carries
        the raw excursions and the reopened journal entry is seeded from them
        (closes the M0.3 accepted limitation — sampling restarted from zero)."""
        pos_a = _open_ratchet_long(self.ops, self.agent_a, TP_SPLIT_PRESETS["40_40_20"])
        trade_id = pos_a.trade_id
        _cycle_at(self.ops, self.agent_a, ENTRY - 100.0)  # adverse, above the 49_850 stop
        _cycle_at(self.ops, self.agent_a, ENTRY + 200.0)  # favorable, below TP1

        published = json.loads(self.ops.string_get(hl_executor_positions()))["BTC"]
        assert published["mae_px"] == pytest.approx(-100.0)
        assert published["mfe_px"] == pytest.approx(200.0)
        assert published["sample_count"] == 3  # entry, adverse, favorable cycles

        agent_b = _agent(self.client)  # fresh process, same Redis
        agent_b._initialize()

        entry_b = agent_b._journal.peek(trade_id)
        assert entry_b is not None
        assert entry_b.mae_px == pytest.approx(-100.0)
        assert entry_b.mfe_px == pytest.approx(200.0)
        assert entry_b.sample_count == 3

        # Seeded extremes keep extending monotonically: a milder adverse mark
        # after the restart must not shrink the surviving MAE.
        _cycle_at(self.ops, agent_b, ENTRY - 50.0)
        entry_b = agent_b._journal.peek(trade_id)
        assert entry_b.mae_px == pytest.approx(-100.0)
        assert entry_b.sample_count == 4

    def test_rehydrate_seeds_zeros_for_legacy_payload_without_excursions(self):
        """A pre-upgrade payload (no mae_px/mfe_px/sample_count) still reopens the
        journal — zeroed seeds, i.e. the old sampling-restarts-now behavior."""
        self.ops.string_set(
            hl_executor_positions(),
            json.dumps({"BTC": {
                "side": "LONG", "size": 0.01, "entry_px": ENTRY, "stop_px": STOP,
                "lifecycle": "ACTIVE", "trade_id": "t_legacy", "opened_at_ms": 1000,
            }}),
            ttl=None,
        )
        agent_b = _agent(self.client)
        agent_b._initialize()

        assert "BTC" in agent_b._open_positions
        entry = agent_b._journal.peek("t_legacy")
        assert entry is not None
        assert (entry.mae_px, entry.mfe_px, entry.sample_count) == (0.0, 0.0, 0)

    def test_rehydrate_seeds_zeros_on_malformed_excursions(self):
        """Garbage excursion values degrade to zeroed seeds — a corrupt seed must
        never cost the trade its journal entry (fail-safe)."""
        self.ops.string_set(
            hl_executor_positions(),
            json.dumps({"BTC": {
                "side": "LONG", "size": 0.01, "entry_px": ENTRY, "stop_px": STOP,
                "lifecycle": "ACTIVE", "trade_id": "t_mal", "opened_at_ms": 1000,
                "mae_px": "garbage", "mfe_px": 200.0, "sample_count": 3,
            }}),
            ttl=None,
        )
        agent_b = _agent(self.client)
        agent_b._initialize()

        entry = agent_b._journal.peek("t_mal")
        assert entry is not None
        assert (entry.mae_px, entry.mfe_px, entry.sample_count) == (0.0, 0.0, 0)

    def test_rehydrate_flatten_still_journals_the_trade(self):
        """A rehydrated position the executor must immediately flatten (no stop
        in the payload) still gets its hl_trade_journal row — seeded MAE/MFE
        included — instead of silently losing the trade's excursion record."""
        from agents.hl_executor_agent import HLExecutorAgent
        from config.loader import load_config
        from storage import hl_fills_repo
        from storage.database import DatabaseManager
        from tests.unit.test_hl_executor_tranches import _hl_config, _risk_config

        self.ops.string_set(
            hl_executor_positions(),
            json.dumps({"BTC": {
                "side": "LONG", "size": 0.01, "entry_px": ENTRY, "stop_px": 0.0,
                "lifecycle": "ACTIVE", "trade_id": "t_no_stop", "opened_at_ms": 1000,
                "mae_px": -100.0, "mfe_px": 200.0, "sample_count": 3,
            }}),
            ttl=None,
        )
        db = DatabaseManager(":memory:")
        hl_fills_repo.initialize_journal(db)
        agent_b = HLExecutorAgent(
            load_config(), _hl_config(), self.client, _risk_config(),
            capital_usd=10_000.0, db=db,
        )
        agent_b._initialize()

        assert "BTC" not in agent_b._open_positions  # flattened, not resumed
        assert agent_b._open_trade_ids == {}         # no stale journal mapping
        rows = db.execute(
            "SELECT exit_reason, mae_R, mfe_R FROM hl_trade_journal"
            " WHERE trade_id = 't_no_stop'"
        ).fetchall()
        assert len(rows) == 1
        exit_reason, mae_r, mfe_r = rows[0]
        assert exit_reason == "flatten"
        assert mae_r == pytest.approx(-0.2)  # seeded -100 / r_unit 500 (entry 50k x 1%)
        assert mfe_r == pytest.approx(0.4)   # seeded +200 / r_unit 500

    def test_rehydrate_skips_terminal_malformed_and_foreign_symbols(self):
        self.ops.string_set(
            hl_executor_positions(),
            json.dumps({
                "BTC": {"side": "LONG", "size": 0.01, "entry_px": 50_000.0,
                        "lifecycle": "FULL_EXIT", "trade_id": "t_done"},
                "ETH": {"side": "LONG", "size": 0.01, "entry_px": 3_000.0,
                        "lifecycle": "ACTIVE", "trade_id": "t_eth"},
                "DOGE": "garbage",
            }),
            ttl=None,
        )
        agent_b = _agent(self.client)  # symbols=["BTC"] only
        agent_b._initialize()
        assert agent_b._open_positions == {}

    def test_rehydrate_can_be_disabled(self):
        _open_ratchet_long(self.ops, self.agent_a, TP_SPLIT_PRESETS["40_40_20"])

        from config.loader import load_config
        from agents.hl_executor_agent import HLExecutorAgent
        from tests.unit.test_hl_executor_tranches import _hl_config, _risk_config

        cfg = _risk_config()
        cfg["rehydrate_positions"] = False
        agent_b = HLExecutorAgent(
            load_config(), _hl_config(), self.client, cfg, capital_usd=10_000.0
        )
        agent_b._initialize()
        assert agent_b._open_positions == {}

    def test_rehydrate_handles_unreadable_key(self):
        from redis_layer.keys import hl_executor_positions

        self.ops.string_set(hl_executor_positions(), "{not json", ttl=None)
        agent_b = _agent(self.client)
        agent_b._initialize()  # must not raise
        assert agent_b._open_positions == {}
