"""SPEC-009 S11.1+S11.2 (Story 08): pre-live gate. Pure (AC-13).

Encodes the SPEC override of the brief: ALL OOS folds must be net-positive (not
60%), and the three ruin thresholds are P(dd>10%)<0.05 / P(dd>20%)<0.01 /
P(ruin@50%)<0.001.
"""

from datetime import date

from validation.archetype_study import ArchetypeMetrics, ArchetypeReport
from validation.gate import GateDecision, PreLiveGate
from validation.monte_carlo import MCResult
from validation.walk_forward import WalkForwardWindow


def _mc(p10=0.02, p20=0.005, p50=0.0) -> MCResult:
    return MCResult(
        n_sims=10_000, n_trades=1000, win_rate=0.4, avg_win_r=2.5, avg_loss_r=1.0,
        risk_pct=0.01, ev_per_trade_r=0.4, median_drawdown_r=5.0, p95_drawdown_r=12.0,
        p99_drawdown_r=18.0, p_ruin_10pct=p10, p_ruin_20pct=p20, p_ruin_50pct=p50,
        median_streak=4.0, p99_streak=11.0,
    )


def _window(net_ev_r: float, skipped: bool = False) -> WalkForwardWindow:
    metrics = {"n_trades": 50, "net_ev_r": net_ev_r, "win_rate": 0.4}
    return WalkForwardWindow(
        in_sample_start=date(2025, 1, 1), in_sample_end=date(2025, 1, 21),
        out_of_sample_start=date(2025, 1, 22), out_of_sample_end=date(2025, 1, 30),
        skipped=skipped, in_sample_metrics=metrics, out_of_sample_metrics=metrics,
    )


def _archetype(empty: bool = False) -> ArchetypeReport:
    if empty:
        return ArchetypeReport(by_key={}, by_regime={})
    cell = ArchetypeMetrics(n=40, win_rate=0.4, avg_r=0.3, median_mfe_r=1.2, avg_mae_r=-0.4, net_ev_r=0.3)
    return ArchetypeReport(by_key={("trend", "trailing"): cell}, by_regime={})


def test_gate_approves_passing_system():
    """AC-11: low ruin + 4 net-positive OOS folds -> approved."""
    decision = PreLiveGate().evaluate(_mc(), [_window(0.2) for _ in range(4)], _archetype())
    assert isinstance(decision, GateDecision)
    assert decision.approved is True


def test_gate_rejects_high_ruin():
    decision = PreLiveGate().evaluate(_mc(p20=0.10), [_window(0.2) for _ in range(4)], _archetype())
    assert decision.approved is False
    assert any("ruin" in r.lower() for r in decision.reasons)


def test_gate_rejects_too_few_windows():
    """Only 2 valid OOS folds < min 3 (SPEC-009 S11.1) -> rejected."""
    decision = PreLiveGate().evaluate(_mc(), [_window(0.2), _window(0.2)], _archetype())
    assert decision.approved is False
    assert any("walk-forward" in r.lower() for r in decision.reasons)


def test_gate_rejects_a_single_negative_oos_fold():
    """SPEC-009 S11.1 override of the brief: one negative OOS fold fails the whole gate."""
    windows = [_window(0.2), _window(0.2), _window(-0.01)]  # 2/3 positive
    decision = PreLiveGate().evaluate(_mc(), windows, _archetype())
    assert decision.approved is False


def test_gate_rejects_too_few_passing_windows():
    windows = [_window(0.2), _window(0.2), _window(-0.1), _window(-0.1), _window(-0.1)]
    decision = PreLiveGate().evaluate(_mc(), windows, _archetype())
    assert decision.approved is False


def test_gate_skipped_windows_excluded_from_validity_count():
    """Skipped (thin) folds don't count toward the min-windows requirement."""
    windows = [_window(0.2), _window(0.2), _window(0.0, skipped=True)]
    decision = PreLiveGate().evaluate(_mc(), windows, _archetype())
    assert decision.approved is False  # only 2 valid folds < 3


def test_gate_reasons_non_empty_on_reject():
    decision = PreLiveGate().evaluate(_mc(p10=0.9), [], _archetype())
    assert decision.approved is False
    assert len(decision.reasons) >= 1


def test_gate_empty_archetype_warns_but_does_not_block():
    decision = PreLiveGate().evaluate(_mc(), [_window(0.2) for _ in range(3)], _archetype(empty=True))
    assert decision.approved is True
    assert any("archetype" in r.lower() for r in decision.reasons)


def test_gate_uses_spec_thresholds_by_default():
    gate = PreLiveGate()
    # Brief proposed 0.05 for the 20% bucket; SPEC mandates 0.01 -> 0.05 must reject.
    decision = gate.evaluate(_mc(p20=0.05), [_window(0.2) for _ in range(3)], _archetype())
    assert decision.approved is False
