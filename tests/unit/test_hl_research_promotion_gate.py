"""§5 promotion-gate report tests — RESEARCH-001 DEV-C (DSR · PF · MC ruin).

Proves the three §5 checks compute honest booleans: PF on hand-computable fixtures,
DSR pinned to the documented primitive composition and monotone in registry inputs
(fail-closed without a registry), and a deterministic empirical trade-shuffle ruin
against the 5% DD breaker. The CLI turns ONE completed run (looked up via the shared
``backtest.run_metrics`` service, HL PR-25 slice 2 / P3) + the §7 ledger into the
report. Named ``test_hl_*`` so the ``make test-hl`` gate collects it; all I/O under
``tmp_path``.
"""

from __future__ import annotations

import json
import math
from statistics import variance

import pytest

from backtest.journal_bridge import record_backtest_trade
from backtest.run_manifest import (
    EXECUTION_MODEL_VERSION,
    BacktestRunError,
    BacktestRunManifest,
    BacktestSourceProvenance,
    config_hash,
)
from exits.trade_journal import ClosedTrade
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
from backtest.run_metrics_types import BacktestRunMetrics
from research.promotion_gate import PromotionGateError
from research.sample_sufficiency import trades_per_year
from storage import backtest_run_repo, hl_fills_repo
from storage.database import DatabaseManager

_STRONG_EDGE = [1.0, -0.4] * 100          # mean 0.3, sr ≈ 0.43/trade over n=200
_TIGHT_TRIALS = [0.4, 0.5, 0.6]           # low cross-trial variance → mild deflation
_WIDE_TRIALS = [0.0, 2.0, 4.0]            # high cross-trial variance → heavy deflation


def _metrics(
    net_r,
    *,
    variant="bt_test",
    run_id="test-run",
    provenance_clean=True,
    code_revision="abc1234",
    execution_model_version=EXECUTION_MODEL_VERSION,
    bar_interval="1d",
    mean_bars_held=1.0,
) -> BacktestRunMetrics:
    """Mint the metrics object the gate demands, standing in for a DB read.

    Every field the real service fills is filled here too — that is the point of
    the typed boundary: a synthetic series cannot reach the gate without the
    caller explicitly asserting the run it claims to come from.
    """
    series = tuple(float(r) for r in net_r)
    return BacktestRunMetrics(
        run_id=run_id,
        variant=variant,
        strategy_id="test_strategy",
        code_revision=code_revision,
        provenance_clean=provenance_clean,
        execution_model_version=execution_model_version,
        config_sha256="0" * 64,
        assumption_flags={"adverse_stop_gaps": 0, "same_bar_ambiguities": 0},
        n_trades=len(series),
        net_r=series,
        gross_r=series,
        net_pnl_usd=0.0,
        capital_usd=10_000.0 if series else None,
        final_equity_usd=10_000.0 if series else None,
        first_exit_ts_ms=1 if series else None,
        last_exit_ts_ms=len(series) if series else None,
        bar_interval=bar_interval,
        observed_bar_ms=60_000,
        mean_bars_held=mean_bars_held if series else None,
    )


def _gate(net_r, *, n_trials=3, trial_sharpes=_TIGHT_TRIALS, **overrides):
    """The gate over a synthetic run.

    ``bar_interval``/``mean_bars_held`` ride on the METRICS, not on the call
    (HL PR-28): DSR's two annualization inputs are properties of the run, and
    routing them through ``_metrics`` is what keeps this helper from re-creating
    the operator-typed copy the gate now refuses.
    """
    kwargs = dict(n_trials=n_trials, trial_sharpes=trial_sharpes)
    metrics_kwargs = {
        key: overrides.pop(key)
        for key in ("variant", "bar_interval", "mean_bars_held")
        if key in overrides
    }
    metrics_kwargs.setdefault("variant", "bt_test")
    kwargs.update(overrides)
    return evaluate_gate(_metrics(net_r, **metrics_kwargs), **kwargs)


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


class TestEveryCriterionGatesTheVerdict:
    """Each §5 criterion must be load-bearing in ``overall_pass`` ON ITS OWN.

    This class replaces an assertion that rebuilt the conjunction from the SAME
    report (``overall_pass is (dsr and pf and ruin)``). Both sides moved together,
    so it could only ever discriminate a conjunct that happened to be the sole
    False — and the fixture it used measures ``(True, True, False)``. Dropping
    DSR *or* PF from the verdict survived the full suite green; only ruin was
    pinned, and only by accident.

    So: one fixture per criterion, each failing EXACTLY the criterion under test
    while the other two pass WITH MARGIN — asserted, not assumed, because a
    fixture that drifts into a second failure silently stops pinning anything.
    A criterion deleted from the conjunction turns its own test red here.
    """

    def test_dsr_alone_can_sink_the_verdict(self) -> None:
        """Six trades: PF 2.5 and zero ruin, but n is far too small for 95%."""
        report = _gate([1.0, -0.4] * 3, risk_per_trade_pct=0.005)

        assert (report.dsr_pass, report.pf_pass, report.ruin_pass) == (False, True, True)
        assert report.overall_pass is False
        # Margins: the two PASSING checks must not be near their thresholds.
        assert report.profit_factor > PF_FLOOR + 0.5
        assert report.ruin_fraction < RUIN_EPSILON / 2
        assert report.dsr_confidence < DSR_CONFIDENCE - 0.1

    def test_pf_alone_can_sink_the_verdict(self) -> None:
        """600 trades at a 1.4 profit factor: DSR is comfortable, ruin is nil,
        and the 1.5 floor is the only thing standing in the way."""
        report = _gate(
            [1.0] * 350 + [-1.0] * 250,
            n_trials=1,
            trial_sharpes=[0.5],
            risk_per_trade_pct=0.0005,
        )

        assert (report.dsr_pass, report.pf_pass, report.ruin_pass) == (True, False, True)
        assert report.overall_pass is False
        assert report.dsr_confidence > DSR_CONFIDENCE + 0.02
        assert report.ruin_fraction < RUIN_EPSILON / 2
        assert report.profit_factor < PF_FLOOR - 0.05

    def test_ruin_alone_can_sink_the_verdict(self) -> None:
        """The same strong edge, risked at 2% per trade: DSR and PF are
        emphatic, and the trade-shuffle breaches the 5% breaker regardless."""
        report = _gate(_STRONG_EDGE, risk_per_trade_pct=0.02)

        assert (report.dsr_pass, report.pf_pass, report.ruin_pass) == (True, True, False)
        assert report.overall_pass is False
        assert report.dsr_confidence > DSR_CONFIDENCE + 0.02
        assert report.profit_factor > PF_FLOOR + 0.5
        assert report.ruin_fraction > RUIN_EPSILON * 10

    def test_all_three_passing_is_the_only_route_to_promotable(self) -> None:
        """The complement — otherwise a verdict hardwired to False would satisfy
        all three tests above."""
        report = _gate(
            [1.0] * 350 + [-0.2] * 250,
            n_trials=1,
            trial_sharpes=[0.5],
            risk_per_trade_pct=0.0005,
        )

        assert (report.dsr_pass, report.pf_pass, report.ruin_pass) == (True, True, True)
        assert report.overall_pass is True


def test_hl_gate_report_dict_is_typed_and_json_able() -> None:
    payload = _gate(_STRONG_EDGE).to_dict()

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


# --- Typed boundary (HL PR-25 slice 3) ----------------------------------------------


@pytest.mark.parametrize(
    "ad_hoc_series",
    [
        pytest.param([2.0, -1.0, 2.0, -1.0], id="list-that-would-have-passed-pf"),
        pytest.param((2.0, -1.0, 2.0, -1.0), id="tuple"),
        pytest.param([], id="empty-list"),
        pytest.param(None, id="none"),
    ],
)
def test_hl_gate_refuses_a_bare_series_at_the_boundary(ad_hoc_series) -> None:
    """A bare sequence — however well-formed — cannot reach the gate.

    This is the structural half of the B4 fix: slice 2 made ``run_metrics`` the
    only honest producer of the promotion series, but a docstring cannot stop a
    caller assembling one from an ad hoc ``net_realized_R IS NOT NULL`` scan.
    The first case would have computed a passing PF of 2.0 — it is refused on
    SHAPE, before any check runs, so the failure names the real defect (wrong
    provenance) instead of surfacing as a plausible verdict.
    """
    with pytest.raises(TypeError, match="BacktestRunMetrics"):
        evaluate_gate(
            ad_hoc_series,
            n_trials=3,
            trial_sharpes=_TIGHT_TRIALS,
            bar_interval="1d",
        )


def test_hl_gate_refuses_an_unidentifiable_build() -> None:
    """B-DIRTY at the gate, not only at the reader.

    ``load_completed_run_metrics(require_clean_revision=False)`` deliberately
    mints a dirty-provenance metrics object so an operator can INSPECT a run.
    Inspecting is not promoting: without this guard that same object evaluates
    to PROMOTABLE, and a verdict off an unidentifiable build is unreproducible.
    The series here is a strong edge — it is refused on provenance, before any
    check runs, so the refusal cannot be mistaken for a weak-edge FAIL.
    """
    dirty = _metrics(_STRONG_EDGE, provenance_clean=False, code_revision="abc1234-dirty")

    with pytest.raises(PromotionGateError, match="abc1234-dirty"):
        evaluate_gate(
            dirty,
            n_trials=3,
            trial_sharpes=_TIGHT_TRIALS,
            bar_interval="1d",
        )


def test_hl_gate_dirty_refusal_exits_1_instead_of_tracebacking(tmp_path, monkeypatch) -> None:
    """The gate's refusal must reach the CLI as an exit-1 ERROR, not a traceback.

    Unreachable through the CLI today — the reader refuses a dirty build first —
    so the wiring is proved by forcing the reader to yield one. That is exactly
    the arm that would rot silently if ``evaluate_gate`` sat outside the try.
    """
    assert issubclass(PromotionGateError, BacktestRunError)
    db = _completed_run_db(tmp_path, [0.8, -0.4], variant="bt_hl_test", run_id="dirty-run")
    monkeypatch.setattr(
        evaluate_promotion_gate.run_metrics,
        "load_completed_run_metrics",
        lambda *a, **kw: _metrics(
            [0.8, -0.4],
            variant="bt_hl_test",
            run_id="dirty-run",
            provenance_clean=False,
            code_revision="abc1234-dirty",
        ),
    )

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "dirty-run",
        "--registry", str(_ledger(tmp_path)), "--bar-interval", "1d",
    ])

    assert rc == 1


def test_hl_gate_cli_refuses_a_bar_interval_contradicting_the_run(tmp_path, capsys) -> None:
    """HL PR-28: the surviving ``--bar-interval`` flag REFUSES on mismatch.

    The operator-boundary half of the fix. Reachable through the real CLI (unlike
    the dirty-build arm above), and it must land as an exit-1 ERROR rather than a
    traceback or — the old behaviour — a silently accepted relabel. The run below
    declares 1d; claiming 1m would have understated cadence and LOWERED the DSR
    hurdle, which is why this is a refusal and not a warning.
    """
    db = _completed_run_db(tmp_path, _STRONG_EDGE, variant="bt_hl_test", run_id="interval-run")

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "interval-run",
        "--registry", str(_ledger(tmp_path)), "--bar-interval", "1m",
    ])

    assert rc == 1
    assert "bar_interval mismatch" in capsys.readouterr().out


def test_hl_gate_cli_derives_the_interval_without_the_flag(tmp_path) -> None:
    """The flag is OPTIONAL — omitting it is the normal path, not a degraded one."""
    db = _completed_run_db(tmp_path, _STRONG_EDGE, variant="bt_hl_test", run_id="derived-run")

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "derived-run",
        "--registry", str(_ledger(tmp_path)),
    ])

    assert rc == 0


def test_hl_gate_provenance_comes_from_the_metrics_not_the_caller() -> None:
    """run_id/variant are read off the run, so a report cannot be mislabelled."""
    report = evaluate_gate(
        _metrics([2.0, -1.0], variant="bt_hl_real", run_id="run-abc"),
        n_trials=3,
        trial_sharpes=_TIGHT_TRIALS,
        bar_interval="1d",
    )

    assert (report.variant, report.run_id) == ("bt_hl_real", "run-abc")
    assert report.n_trades == 2


def test_hl_gate_reader_uses_net_r_from_one_explicit_run(tmp_path) -> None:
    """A promotion verdict must not read gross R or commingle a prior rerun.

    ``old-run`` is a SEPARATE completed run under the same variant — proves
    ``run_metrics`` (which the CLI now goes through) scopes strictly to the
    caller's ``run_id``, never aggregating across reruns of the same variant.
    """
    _completed_run_db(tmp_path, [0.2], variant="bt_hl_test", run_id="old-run")
    db = _completed_run_db(tmp_path, [0.8, -0.4], variant="bt_hl_test", run_id="new-run")

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "new-run",
        "--registry", str(_ledger(tmp_path)), "--bar-interval", "1d",
    ])

    assert rc == 0


# --- CLI ----------------------------------------------------------------------------


def _completed_run_db(
    tmp_path,
    net_r,
    *,
    variant="bt_hl_test",
    run_id="run-1",
    code_revision="abc1234",
    db_name="journal.db",
    execution_model_version=EXECUTION_MODEL_VERSION,
):
    """A REAL completed run: manifest + one journal row per net-R value.

    Mirrors what ``PipelineBacktester.run(..., db=db)`` leaves behind — the CLI
    reads through ``backtest.run_metrics``, which refuses anything but a
    genuinely completed manifest (unknown/running/failed, NULL net columns,
    count drift, unknown/dirty ``code_revision``), so these fixtures build the
    real ``backtest_runs`` + ``hl_trade_journal`` shape rather than a bare
    ad hoc table.
    """
    db_path = tmp_path / db_name
    db = DatabaseManager(str(db_path))
    hl_fills_repo.initialize_journal(db)
    backtest_run_repo.initialize_backtest_runs(db)
    manifest = BacktestRunManifest(
        run_id=run_id,
        strategy_id="hl_test",
        variant=variant,
        provenance=BacktestSourceProvenance(source="Static", parameters={}),
        config={"bar_interval": "1d"},
        config_sha256=config_hash({"bar_interval": "1d"}),
        code_revision=code_revision,
        execution_model_version=execution_model_version,
        started_at=1_000.0,
    )
    backtest_run_repo.start(db, manifest)
    for i, r in enumerate(net_r):
        record_backtest_trade(
            db,
            ClosedTrade(
                # run_id embedded (mirrors PipelineBacktester's real trade_id
                # convention) so two runs sharing a variant never collide on
                # UNIQUE(trade_id, variant) — a same-variant rerun dropping a
                # row here would silently understate persisted_trade_count for
                # THIS run, not the other one.
                trade_id=f"{run_id}-t{i}",
                symbol="BTC",
                side="LONG",
                entry_px=100.0,
                exit_px=101.0,
                entry_ts_ms=i,
                exit_ts_ms=i + 1,
                time_in_trade_sec=60.0,
                capital_usd=10_000.0,
                risk_pct=0.005,
                r_unit=1.0,
                realized_R=r + 10.0,
                mae_R=-1.0,
                mfe_R=1.0,
                exit_reason="target_hit",
                regime=None,
                setup_id=None,
                variant=variant,
                run_id=run_id,
                net_realized_R=r,
                net_pnl_usd=r * 100.0,
            ),
        )
    backtest_run_repo.complete(
        db,
        run_id,
        expected_trade_count=len(net_r),
        persisted_trade_count=len(net_r),
        event_digest="digest",
        event_count=len(net_r),
        assumption_flags={},
        observed_bar_ms=60_000,
    )
    db.close()
    return db_path


def _ledger(tmp_path):
    path = tmp_path / "experiments.jsonl"
    for i, sharpes in enumerate(([0.4, 0.6], [0.45, 0.55], [0.5, 0.7])):
        append_experiment(
            path, {"cfg": i}, in_sample_sharpe=1.0, oos_fold_sharpes=sharpes,
            n_trades=100, git_sha="test", git_dirty=False,
        )
    return path


def test_hl_gate_cli_prints_and_writes_report(tmp_path, capsys) -> None:
    db = _completed_run_db(tmp_path, _STRONG_EDGE, run_id="run-1")
    out = tmp_path / "gate.json"

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "run-1",
        "--registry", str(_ledger(tmp_path)),
        "--bar-interval", "1d", "--out", str(out),
    ])

    assert rc == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["dsr_pass"] is True
    assert payload["n_trades"] == len(_STRONG_EDGE)
    assert payload["n_trials"] == 3
    assert payload["run_id"] == "run-1"
    assert "§5" in capsys.readouterr().out


def test_hl_gate_cli_fails_closed_on_missing_registry(tmp_path, capsys) -> None:
    db = _completed_run_db(tmp_path, _STRONG_EDGE, run_id="run-1")

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "run-1",
        "--registry", str(tmp_path / "absent.jsonl"), "--bar-interval", "1d",
    ])

    assert rc == 0  # the fail-closed report IS the honest output
    assert "registry" in capsys.readouterr().out


def test_hl_gate_cli_errors_on_pre_v1_execution_model(tmp_path, capsys) -> None:
    """P7: a run recorded under the OPTIMISTIC pre-v1 fill model is refused at the
    CLI boundary, not merely inside ``evaluate_gate``.

    This test is what makes ``_completed_run_db``'s default version bump safe. That
    fixture now records ``EXECUTION_MODEL_VERSION`` (it claims to mirror what
    ``PipelineBacktester.run`` leaves behind, and under v1 that is what it leaves
    behind) — so without this case, a regression that dropped the check entirely
    would go unnoticed: every other fixture would simply be recording an accepted
    version.
    """
    db = _completed_run_db(
        tmp_path, _STRONG_EDGE, run_id="run-v0", execution_model_version="ohlc-threshold-v0"
    )

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "run-v0",
        "--registry", str(_ledger(tmp_path)), "--bar-interval", "1d",
    ])

    assert rc == 1
    out = capsys.readouterr().out
    assert "execution_model_version" in out
    assert "ohlc-threshold-v0" in out


def test_hl_gate_report_carries_the_execution_model_and_flags(tmp_path, capsys) -> None:
    """P7 requires the flags REPORTED. A run whose manifest recorded gap/ambiguity
    counts must surface them in the verdict rather than have them stop at the DB."""
    db = _completed_run_db(tmp_path, _STRONG_EDGE, run_id="run-flags")
    _set_assumption_flags(db, "run-flags", {"adverse_stop_gaps": 4, "same_bar_ambiguities": 2})

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "run-flags",
        "--registry", str(_ledger(tmp_path)), "--bar-interval", "1d",
    ])

    assert rc == 0
    out = capsys.readouterr().out
    assert EXECUTION_MODEL_VERSION in out
    assert "adverse_stop_gaps=4" in out
    assert "same_bar_ambiguities=2" in out


def _set_assumption_flags(db_path, run_id: str, flags: dict) -> None:
    """Stamp flags onto an already-completed manifest row.

    Written directly rather than replayed: this file tests the GATE's reporting
    contract, and the producer side (``PipelineBacktester`` counting real gapped
    bars) is pinned independently in ``test_backtest_exit_trace_conformance``.
    """
    db = DatabaseManager(str(db_path))
    db.execute(
        "UPDATE backtest_runs SET assumption_flags_json = ? WHERE run_id = ?",
        (json.dumps(flags, sort_keys=True), run_id),
    )
    db.commit()
    db.close()


def test_hl_gate_cli_errors_on_missing_db(tmp_path, capsys) -> None:
    rc = evaluate_promotion_gate.main([
        "--db", str(tmp_path / "absent.db"), "--variant", "x", "--run-id", "run-1",
        "--registry", str(tmp_path / "absent.jsonl"), "--bar-interval", "1d",
    ])

    assert rc == 1
    assert "ERROR" in capsys.readouterr().out


def test_hl_gate_cli_errors_on_dirty_revision(tmp_path, capsys) -> None:
    """B-DIRTY: the promotion gate (unlike run_backtest.py's summary) REFUSES an
    unknown/dirty ``code_revision`` — nothing unidentifiable enters a promotion
    verdict."""
    db = _completed_run_db(
        tmp_path, _STRONG_EDGE, run_id="run-dirty", code_revision="abc1234-dirty"
    )

    rc = evaluate_promotion_gate.main([
        "--db", str(db), "--variant", "bt_hl_test", "--run-id", "run-dirty",
        "--registry", str(_ledger(tmp_path)), "--bar-interval", "1d",
    ])

    assert rc == 1
    err = capsys.readouterr().out
    assert "ERROR" in err
    assert "dirty" in err
