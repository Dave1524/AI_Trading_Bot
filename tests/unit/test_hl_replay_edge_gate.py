"""Unit tests for the offline edge-gate replay tool (pure core).

Mirrors the 2026-06-15 §4 what-if: per-fill TP1 distance + RR, gate filters, and
$ aggregation over realized hl_fills row dicts. No database — the pure functions
take plain dicts so the math is tested in isolation.
"""

from __future__ import annotations

import os
import sys

import pytest

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from scripts.replay_edge_gate import (  # noqa: E402
    Scenario,
    append_csv,
    by_rr_bucket,
    by_setup,
    fee_R,
    gross_R,
    net_R,
    passes_gate,
    risk_usd,
    rr_ratio,
    run_scenarios,
    stop_bps,
    summarize,
    summarize_r,
    summary_row,
    tp1_bps,
    widen_stop_row,
)


def _fill(**overrides) -> dict:
    base = {
        "setup_id": "hl_trend_continuation",
        "fill_px": 50_000.0,
        "target_px": 50_060.0,   # 12 bps
        "stop_loss_px": 49_950.0,  # 10 bps risk -> RR 1.2
        "gross_pnl_usd": 0.10,
        "fee_usd": 0.05,
        "net_pnl_usd": 0.05,
    }
    base.update(overrides)
    return base


class TestTp1Bps:
    def test_long_distance(self):
        assert tp1_bps(_fill(fill_px=50_000.0, target_px=50_060.0)) == pytest.approx(12.0)

    def test_short_distance_is_absolute(self):
        assert tp1_bps(_fill(fill_px=50_000.0, target_px=49_940.0)) == pytest.approx(12.0)

    @pytest.mark.parametrize("bad", [{"target_px": None}, {"fill_px": None}, {"fill_px": 0.0}])
    def test_unmeasurable_returns_none(self, bad):
        assert tp1_bps(_fill(**bad)) is None


class TestRrRatio:
    def test_rr(self):
        # |target−fill| = 60, |fill−stop| = 50 -> 1.2
        assert rr_ratio(_fill(target_px=50_060.0, stop_loss_px=49_950.0)) == pytest.approx(1.2)

    def test_zero_risk_returns_none(self):
        assert rr_ratio(_fill(stop_loss_px=50_000.0)) is None

    def test_missing_stop_returns_none(self):
        assert rr_ratio(_fill(stop_loss_px=None)) is None


class TestPassesGate:
    def test_baseline_keeps_everything(self):
        assert passes_gate(_fill(target_px=50_001.0), Scenario("base")) is True

    def test_tp1_floor_pass_and_fail(self):
        s = Scenario("floor", min_tp1_bps=20.0)
        assert passes_gate(_fill(target_px=50_120.0), s) is True   # 24 bps
        assert passes_gate(_fill(target_px=50_060.0), s) is False  # 12 bps

    def test_unmeasurable_tp1_dropped_when_threshold_active(self):
        assert passes_gate(_fill(target_px=None), Scenario("floor", min_tp1_bps=10.0)) is False

    def test_rr_floor(self):
        s = Scenario("rr", min_rr=1.5)
        assert passes_gate(_fill(target_px=50_100.0, stop_loss_px=49_950.0), s) is True   # RR 2.0
        assert passes_gate(_fill(target_px=50_060.0, stop_loss_px=49_950.0), s) is False  # RR 1.2

    def test_drop_setups(self):
        s = Scenario("drop", drop_setups=("hl_trend_continuation",))
        assert passes_gate(_fill(setup_id="hl_trend_continuation"), s) is False
        assert passes_gate(_fill(setup_id="hl_v_reversal"), s) is True


class TestSummarize:
    def test_sums_and_average(self):
        rows = [_fill(gross_pnl_usd=1.0, fee_usd=0.2, net_pnl_usd=0.8),
                _fill(gross_pnl_usd=-0.5, fee_usd=0.1, net_pnl_usd=-0.6)]
        s = summarize(rows)
        assert s.n == 2
        assert s.gross_usd == pytest.approx(0.5)
        assert s.fees_usd == pytest.approx(0.3)
        assert s.net_usd == pytest.approx(0.2)
        assert s.avg_net_usd == pytest.approx(0.1)

    def test_empty_is_zero_no_div_by_zero(self):
        s = summarize([])
        assert s.n == 0 and s.avg_net_usd == 0.0


class TestRunScenariosAndBySetup:
    def test_run_scenarios_filters_per_scenario(self):
        rows = [
            _fill(target_px=50_120.0, net_pnl_usd=1.0),   # 24 bps
            _fill(target_px=50_060.0, net_pnl_usd=-0.5),  # 12 bps
        ]
        scenarios = (Scenario("base"), Scenario("tp20", min_tp1_bps=20.0))
        results = dict((s.name, summ) for s, summ in run_scenarios(rows, scenarios))
        assert results["base"].n == 2
        assert results["tp20"].n == 1           # only the 24-bip row survives
        assert results["tp20"].net_usd == pytest.approx(1.0)

    def test_by_setup_groups(self):
        rows = [
            _fill(setup_id="hl_trend_continuation", net_pnl_usd=-1.0),
            _fill(setup_id="hl_trend_continuation", net_pnl_usd=-0.5),
            _fill(setup_id="hl_v_reversal", net_pnl_usd=0.3),
        ]
        groups = by_setup(rows)
        assert groups["hl_trend_continuation"].n == 2
        assert groups["hl_trend_continuation"].net_usd == pytest.approx(-1.5)
        assert groups["hl_v_reversal"].n == 1


class TestSummaryRowAndCsv:
    _ROWS = [
        _fill(setup_id="hl_trend_continuation", target_px=50_150.0, net_pnl_usd=-1.0),  # 30 bps
        _fill(setup_id="hl_v_reversal", target_px=50_200.0, net_pnl_usd=1.4),           # 40 bps
        _fill(setup_id="hl_trend_continuation", target_px=50_040.0, net_pnl_usd=-0.5),  # 8 bps
    ]

    def test_summary_row_values(self):
        row = summary_row(self._ROWS, floor_bps=24.0, run_at="2026-06-15T22:00:00Z")
        assert row["run_at"] == "2026-06-15T22:00:00Z"
        assert row["total_n"] == 3
        assert row["baseline_net_usd"] == pytest.approx(-0.1)
        assert row["shipped_floor_bps"] == pytest.approx(24.0)
        assert row["shipped_n"] == 2                       # 30-bip + 40-bip survive, 8-bip dropped
        assert row["shipped_net_usd"] == pytest.approx(0.4)
        assert row["trend_continuation_net_usd"] == pytest.approx(-1.5)

    def test_summary_row_empty_is_all_zero(self):
        row = summary_row([], floor_bps=24.0, run_at="t")
        assert row["total_n"] == 0
        assert row["shipped_net_usd"] == 0.0

    def test_append_csv_writes_header_then_appends(self, tmp_path):
        path = str(tmp_path / "sub" / "edge_gate_replay.csv")  # parent created on demand
        append_csv(path, summary_row(self._ROWS, 24.0, "t1"))
        append_csv(path, summary_row([], 24.0, "t2"))
        lines = (tmp_path / "sub" / "edge_gate_replay.csv").read_text().strip().splitlines()
        assert lines[0].startswith("run_at,")   # header once
        assert len(lines) == 3                   # header + 2 data rows
        assert lines[1].startswith("t1,")
        assert lines[2].startswith("t2,")


# ── Phase 0 R-space instrumentation ───────────────────────────────────────────


def _rfill(**overrides) -> dict:
    """A closed fill with a measurable R leg (size + stop + gross/net $)."""
    base = {
        "setup_id": "hl_trend_continuation",
        "side": "LONG",
        "size": 1.0,
        "fill_px": 50_000.0,
        "stop_loss_px": 49_900.0,   # 100-point stop = 20 bps; risk_usd = 100 * size
        "target_px": 50_200.0,      # RR 2.0
        "gross_pnl_usd": 150.0,     # gross_R = 150 / 100 = 1.5
        "fee_usd": 5.0,
        "net_pnl_usd": 145.0,
    }
    base.update(overrides)
    return base


class TestStopBps:
    def test_long_distance(self):
        assert stop_bps(_rfill(fill_px=50_000.0, stop_loss_px=49_900.0)) == pytest.approx(20.0)

    def test_short_distance_is_absolute(self):
        assert stop_bps(_rfill(fill_px=50_000.0, stop_loss_px=50_100.0)) == pytest.approx(20.0)

    @pytest.mark.parametrize("bad", [{"stop_loss_px": None}, {"fill_px": None}, {"fill_px": 0.0}])
    def test_unmeasurable_returns_none(self, bad):
        assert stop_bps(_rfill(**bad)) is None


class TestRiskUsd:
    def test_risk_is_distance_times_size(self):
        assert risk_usd(_rfill(size=0.5)) == pytest.approx(50.0)   # 100 * 0.5

    def test_zero_distance_returns_none(self):
        assert risk_usd(_rfill(stop_loss_px=50_000.0)) is None

    def test_missing_size_returns_none(self):
        assert risk_usd(_rfill(size=None)) is None


class TestGrossFeeNetR:
    def test_gross_r(self):
        assert gross_R(_rfill(gross_pnl_usd=150.0, size=1.0)) == pytest.approx(1.5)

    def test_fee_r_is_cost_over_stop_bps(self):
        # round_trip 10 bps / stop 20 bps = 0.5 R of fee drag.
        assert fee_R(_rfill(), 10.0) == pytest.approx(0.5)

    def test_tight_stop_amplifies_fee_r(self):
        # Halve the stop (10 bps) -> fee_R doubles at the same cost (the keystone).
        assert fee_R(_rfill(stop_loss_px=49_950.0), 10.0) == pytest.approx(1.0)

    def test_net_r_is_gross_minus_fee(self):
        # gross 1.5 - fee 0.5 = 1.0 net R at 10 bps round-trip.
        assert net_R(_rfill(), 10.0) == pytest.approx(1.0)

    def test_net_r_falls_as_assumed_cost_rises(self):
        assert net_R(_rfill(), 5.0) > net_R(_rfill(), 15.0)

    @pytest.mark.parametrize("fn", [gross_R, lambda r: fee_R(r, 10.0), lambda r: net_R(r, 10.0)])
    def test_unmeasurable_returns_none(self, fn):
        assert fn(_rfill(stop_loss_px=None)) is None


class TestNetRScenarioGate:
    def test_min_net_r_filters_per_round_trip_cost(self):
        keep = _rfill()                                  # net_R(10) = 1.0
        drop = _rfill(gross_pnl_usd=30.0)                # gross 0.3, net_R(10) = -0.2
        s = Scenario("netR", min_net_r=0.5, round_trip_bps=10.0)
        assert passes_gate(keep, s) is True
        assert passes_gate(drop, s) is False

    def test_unmeasurable_net_r_is_dropped(self):
        s = Scenario("netR", min_net_r=0.5, round_trip_bps=10.0)
        assert passes_gate(_rfill(stop_loss_px=None), s) is False


class TestSummarizeR:
    def test_means_and_net_usd_side_by_side(self):
        rows = [_rfill(gross_pnl_usd=150.0, net_pnl_usd=145.0),     # gross_R 1.5
                _rfill(gross_pnl_usd=50.0, net_pnl_usd=45.0)]        # gross_R 0.5
        s = summarize_r(rows, round_trip_bps=10.0)
        assert s.n == 2
        assert s.net_usd == pytest.approx(190.0)                    # the $ truth, unchanged
        assert s.mean_gross_R == pytest.approx(1.0)                 # (1.5 + 0.5) / 2
        assert s.mean_fee_R == pytest.approx(0.5)                   # both 20 bps stops
        assert s.mean_net_R == pytest.approx(0.5)                   # 1.0 - 0.5

    def test_empty_is_zero_no_crash(self):
        s = summarize_r([], round_trip_bps=10.0)
        assert s.n == 0 and s.net_usd == 0.0
        assert s.mean_gross_R is None and s.mean_net_R is None


class TestByRrBucket:
    def test_groups_by_planned_rr(self):
        rows = [
            _rfill(target_px=50_200.0, stop_loss_px=49_900.0),   # RR 2.0
            _rfill(target_px=50_120.0, stop_loss_px=49_900.0),   # RR 1.2
        ]
        groups = by_rr_bucket(rows, round_trip_bps=10.0)
        assert groups["RR [2.00, inf)"].n == 1
        assert groups["RR [1.00, 1.25)"].n == 1

    def test_unmeasurable_rr_dropped(self):
        assert by_rr_bucket([_rfill(stop_loss_px=None)], round_trip_bps=10.0) == {}


class TestWidenStopRow:
    def test_widens_tight_stop_and_cuts_fee_r(self):
        tight = _rfill(fill_px=50_000.0, stop_loss_px=49_950.0)   # 10 bps
        wide = widen_stop_row(tight, min_stop_bps=30.0)
        assert stop_bps(wide) == pytest.approx(30.0)
        assert wide["stop_loss_px"] == pytest.approx(49_850.0)    # LONG: stop moves down
        assert fee_R(wide, 10.0) < fee_R(tight, 10.0)             # wider stop -> less fee drag

    def test_short_side_moves_stop_up(self):
        tight = _rfill(side="SHORT", fill_px=50_000.0, stop_loss_px=50_050.0)  # 10 bps
        wide = widen_stop_row(tight, min_stop_bps=30.0)
        assert wide["stop_loss_px"] == pytest.approx(50_150.0)

    def test_already_wide_is_untouched(self):
        wide_enough = _rfill(stop_loss_px=49_800.0)              # 40 bps >= 30
        assert widen_stop_row(wide_enough, min_stop_bps=30.0)["stop_loss_px"] == pytest.approx(49_800.0)
