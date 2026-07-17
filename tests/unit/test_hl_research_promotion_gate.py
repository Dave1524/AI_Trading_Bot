"""§5 promotion-gate report tests — RESEARCH-001 DEV-C (DSR · PF · MC ruin).

Proves the three §5 checks compute honest booleans: PF on hand-computable fixtures,
DSR pinned to the documented primitive composition and monotone in registry inputs
(fail-closed without a registry), and a deterministic empirical trade-shuffle ruin
against the 5% DD breaker. The CLI turns a journal variant + ledger into the report
without touching ``src/backtest/`` or ``scripts/``. Named ``test_hl_*`` so the
``make test-hl`` gate collects it; all I/O under ``tmp_path``.
"""

from __future__ import annotations

import json
import math
import sqlite3
from statistics import variance

import pytest

from research import evaluate_promotion_gate
from research.deflated_sharpe import (
    expected_max_sharpe,
    probabilistic_sharpe_ratio,
    return_moments,
    sharpe_ratio,
)
from research.experiment_registry import append as append_experiment
from research.promotion_gate import (
    DSR_CONFIDENCE,
    PF_FLOOR,
    RUIN_EPSILON,
    evaluate_gate,
)
from research.sample_sufficiency import trades_per_year

_STRONG_EDGE = [1.0, -0.4] * 100          # mean 0.3, sr ≈ 0.43/trade over n=200
_TIGHT_TRIALS = [0.4, 0.5, 0.6]           # low cross-trial variance → mild deflation
_WIDE_TRIALS = [0.0, 2.0, 4.0]            # high cross-trial variance → heavy deflation


def _gate(net_r, *, n_trials=3, trial_sharpes=_TIGHT_TRIALS, **overrides):
    kwargs = dict(
        n_trials=n_trials,
        trial_sharpes=trial_sharpes,
        bar_interval="1d",
        mean_bars_held=1.0,
        variant="bt_test",
    )
    kwargs.update(overrides)
    return evaluate_gate(net_r, **kwargs)


# --- Profit Factor -----------------------------------------------------------------


def test_hl_gate_pf_exact_on_known_series() -> None:
    """Wins 2+2 / losses 1+1 → PF exactly 2.0, passes the 1.5 floor."""
    report = _gate([2.0, -1.0, 2.0, -1.0])

    assert report.profit_factor == pytest.approx(2.0)
    assert report.pf_pass is True


def test_hl_gate_pf_fails_on_mirrored_losing_series() -> None:
    report = _gate([1.0, -2.0, 1.0, -2.0])

    assert report.profit_factor == pytest.approx(0.5)
    assert report.pf_pass is False


def test_hl_gate_pf_zero_losses_is_inf_pass_with_flag() -> None:
    report = _gate([0.5, 0.7, 0.6, 0.8])

    assert math.isinf(report.profit_factor)
    assert report.pf_pass is True
    assert "pf" in report.reasons
    assert report.to_dict()["profit_factor"] == "inf"


def test_hl_gate_pf_zero_winners_fails() -> None:
    report = _gate([-0.5, -0.7])

    assert report.profit_factor == 0.0
    assert report.pf_pass is False


# --- DSR ---------------------------------------------------------------------------


def test_hl_gate_dsr_definition_is_pinned_to_primitives() -> None:
    """The report's confidence equals the documented primitive composition exactly."""
    net_r = _STRONG_EDGE
    report = _gate(net_r)

    sr = sharpe_ratio(net_r)
    _, _, skew, kurt = return_moments(net_r)
    per_trade_bar = 1.0 / math.sqrt(trades_per_year("1d", mean_bars_held=1.0))
    benchmark = expected_max_sharpe(variance(_TIGHT_TRIALS), 3) + per_trade_bar
    expected = probabilistic_sharpe_ratio(sr, len(net_r), skew, kurt, benchmark=benchmark)

    assert report.dsr_confidence == pytest.approx(expected)
    assert report.per_trade_sharpe == pytest.approx(sr)
    assert report.dsr_pass is (expected >= DSR_CONFIDENCE)


def test_hl_gate_dsr_passes_strong_edge_and_deflation_is_monotone() -> None:
    """Strong edge + tight registry passes; a wide/high-variance registry drags it to fail."""
    tight = _gate(_STRONG_EDGE, trial_sharpes=_TIGHT_TRIALS)
    wide = _gate(_STRONG_EDGE, trial_sharpes=_WIDE_TRIALS)

    assert tight.dsr_pass is True
    assert wide.dsr_pass is False
    assert wide.dsr_confidence < tight.dsr_confidence


def test_hl_gate_dsr_fails_closed_without_registry() -> None:
    """Missing/empty registry → DSR False with an explicit N-unknown reason, never a silent pass."""
    report = _gate(_STRONG_EDGE, n_trials=0, trial_sharpes=[])

    assert report.dsr_pass is False
    assert "registry" in report.reasons["dsr"]
    assert report.overall_pass is False


def test_hl_gate_dsr_fails_below_two_trades_without_crash() -> None:
    report = _gate([0.5])

    assert report.dsr_pass is False
    assert report.dsr_confidence is None


# --- MC trade-shuffle ruin ----------------------------------------------------------


def test_hl_gate_ruin_certain_when_loss_mass_is_ordering_independent() -> None:
    """10 × −1R at 1% risk ≈ −9.6% in every permutation → ruin 1.0, fail."""
    report = _gate([-1.0] * 10, risk_per_trade_pct=0.01)

    assert report.ruin_fraction == 1.0
    assert report.ruin_pass is False


def test_hl_gate_ruin_zero_for_low_variance_profitable_series() -> None:
    report = _gate([0.5] * 20, risk_per_trade_pct=0.005)

    assert report.ruin_fraction == 0.0
    assert report.ruin_pass is True


def test_hl_gate_ruin_is_deterministic_under_seed() -> None:
    # Two -3R losses at 1% risk breach 5% DD only when adjacent in the shuffle —
    # ruin is ordering-dependent (strictly inside (0, 1)) and must be seed-stable.
    series = [1.0] * 50 + [-3.0] * 2
    first = _gate(series, risk_per_trade_pct=0.01, mc_seed=7)
    second = _gate(series, risk_per_trade_pct=0.01, mc_seed=7)

    assert first.ruin_fraction == second.ruin_fraction
    assert 0.0 < first.ruin_fraction < 1.0


# --- Verdict & report shape ---------------------------------------------------------


def test_hl_gate_overall_is_and_of_three_booleans_in_dict() -> None:
    report = _gate(_STRONG_EDGE)
    payload = report.to_dict()

    assert payload["overall_pass"] is (
        payload["dsr_pass"] and payload["pf_pass"] and payload["ruin_pass"]
    )
    for key in ("dsr_pass", "pf_pass", "ruin_pass", "overall_pass"):
        assert isinstance(payload[key], bool)
    for key in ("variant", "n_trades", "n_trials", "cost_bps"):
        assert key in payload
    json.dumps(payload)  # strictly JSON-able


def test_hl_gate_zero_trades_fails_all_three_with_reasons() -> None:
    report = _gate([])

    assert (report.dsr_pass, report.pf_pass, report.ruin_pass) == (False, False, False)
    assert report.overall_pass is False
    assert set(report.reasons) >= {"dsr", "pf", "ruin"}


def test_hl_gate_thresholds_match_locked_constants() -> None:
    assert DSR_CONFIDENCE == 0.95
    assert PF_FLOOR == 1.5
    assert RUIN_EPSILON == 0.01


def test_hl_gate_reader_uses_net_r_from_one_explicit_run(tmp_path) -> None:
    """A promotion verdict must not read gross R or commingle a prior rerun."""
    db = tmp_path / "journal.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE hl_trade_journal "
            "(trade_id TEXT, variant TEXT, run_id TEXT, realized_R REAL, "
            "net_realized_R REAL, exit_ts_ms INTEGER)"
        )
        conn.executemany(
            "INSERT INTO hl_trade_journal VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("old-1", "bt_hl_test", "old-run", 3.0, 0.2, 1),
                ("new-1", "bt_hl_test", "new-run", 3.0, 0.8, 2),
                ("new-2", "bt_hl_test", "new-run", 2.0, -0.4, 3),
            ],
        )

    assert evaluate_promotion_gate._net_r_series(
        str(db), "bt_hl_test", run_id="new-run"
    ) == [0.8, -0.4]


# --- CLI ----------------------------------------------------------------------------


def _journal_db(tmp_path, net_r, variant="bt_hl_test", run_id="run-1"):
    db = tmp_path / "journal.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE hl_trade_journal "
            "(trade_id TEXT, variant TEXT, run_id TEXT, realized_R REAL, "
            "net_realized_R REAL, exit_ts_ms INTEGER)"
        )
        conn.executemany(
            "INSERT INTO hl_trade_journal VALUES (?, ?, ?, ?, ?, ?)",
            [(f"t{i}", variant, run_id, r + 10.0, r, i) for i, r in enumerate(net_r)],
        )
    return db


def _ledger(tmp_path):
    path = tmp_path / "experiments.jsonl"
    for i, sharpes in enumerate(([0.4, 0.6], [0.45, 0.55], [0.5, 0.7])):
        append_experiment(
            path, {"cfg": i}, in_sample_sharpe=1.0, oos_fold_sharpes=sharpes,
            n_trades=100, git_sha="test", git_dirty=False,
        )
    return path


def test_hl_gate_cli_prints_and_writes_report(tmp_path, capsys) -> None:
    db = _journal_db(tmp_path, _STRONG_EDGE)
    out = tmp_path / "gate.json"

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "run-1",
        "--registry", str(_ledger(tmp_path)),
        "--bar-interval", "1d", "--mean-bars-held", "1.0", "--out", str(out),
    ])

    assert rc == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["dsr_pass"] is True
    assert payload["n_trades"] == len(_STRONG_EDGE)
    assert payload["n_trials"] == 3
    assert payload["run_id"] == "run-1"
    assert "§5" in capsys.readouterr().out


def test_hl_gate_cli_fails_closed_on_missing_registry(tmp_path, capsys) -> None:
    db = _journal_db(tmp_path, _STRONG_EDGE)

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "run-1",
        "--registry", str(tmp_path / "absent.jsonl"), "--bar-interval", "1d",
    ])

    assert rc == 0  # the fail-closed report IS the honest output
    assert "registry" in capsys.readouterr().out


def test_hl_gate_cli_errors_on_missing_db(tmp_path, capsys) -> None:
    rc = evaluate_promotion_gate.main([
        "--db", str(tmp_path / "absent.db"), "--variant", "x", "--run-id", "run-1",
        "--registry", str(tmp_path / "absent.jsonl"), "--bar-interval", "1d",
    ])

    assert rc == 1
    assert "ERROR" in capsys.readouterr().out
