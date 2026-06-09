"""SPEC-009 S11 (Story 08): ReportWriter -> JSON + equity CSV + RunStore (AC-07, AC-12)."""

import csv
import json
from datetime import date

from storage.run_store import RunStore
from validation.archetype_study import ArchetypeReport
from validation.gate import GateDecision
from validation.monte_carlo import MCResult
from validation.report import ReportWriter
from validation.walk_forward import WalkForwardWindow


def _mc():
    return MCResult(
        n_sims=100, n_trades=20, win_rate=0.5, avg_win_r=2.0, avg_loss_r=1.0, risk_pct=0.01,
        ev_per_trade_r=0.5, median_drawdown_r=3.0, p95_drawdown_r=8.0, p99_drawdown_r=12.0,
        p_ruin_10pct=0.02, p_ruin_20pct=0.004, p_ruin_50pct=0.0, median_streak=3.0, p99_streak=9.0,
    )


def _window(skipped=False, net=0.2):
    metrics = {"n_trades": 40, "net_ev_r": net, "win_rate": 0.45}
    return WalkForwardWindow(
        in_sample_start=date(2025, 1, 1), in_sample_end=date(2025, 1, 21),
        out_of_sample_start=date(2025, 1, 22), out_of_sample_end=date(2025, 1, 30),
        skipped=skipped, in_sample_metrics=metrics, out_of_sample_metrics=metrics,
    )


def _archetype():
    return ArchetypeReport(by_key={}, by_regime={})


def test_report_writes_summary_and_equity_files(tmp_path):
    paths = ReportWriter().write(
        out_dir=str(tmp_path / "out"),
        mc_result=_mc(),
        wf_results=[_window(), _window()],
        archetype_report=_archetype(),
        gate_decision=GateDecision(approved=True, reasons=["PASS"]),
        config_snapshot={"risk_pct": 0.01},
    )
    summary = json.loads(open(paths.summary_json).read())
    assert summary["run_metrics"]["gate_approved"] is True
    assert summary["run_metrics"]["n_windows"] == 2
    assert summary["run_metrics"]["avg_net_ev_r"] == 0.2
    rows = list(csv.reader(open(paths.equity_csv)))
    assert rows[0] == ["trade_index", "equity"]
    assert len(rows) == 1 + 1 + 20  # header + t0 + n_trades


def test_report_persists_run_metrics_to_run_store(tmp_path):
    """AC-12: RunStore.start_run/end_run called; metrics carry the gate audit keys."""
    store = RunStore(str(tmp_path / "runs.db"))
    store.initialize()
    paths = ReportWriter(run_store=store).write(
        out_dir=str(tmp_path / "out"),
        mc_result=_mc(),
        wf_results=[_window(), _window(), _window(skipped=True)],
        archetype_report=_archetype(),
        gate_decision=GateDecision(approved=False, reasons=["FAIL ruin"]),
        config_snapshot={"risk_pct": 0.01},
        code_version="abc123",
    )
    assert paths.run_id is not None
    stored = store.get_run(paths.run_id)["metrics"]
    for key in ("gate_approved", "p_ruin_20pct", "n_windows", "avg_net_ev_r"):
        assert key in stored
    assert stored["n_valid_windows"] == 2  # one window skipped
    assert stored["gate_approved"] is False
