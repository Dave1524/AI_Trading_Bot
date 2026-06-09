"""SPEC-009 S7.2 (Story 08): per-archetype / per-regime expectancy. Pure (AC-13).

Closes EXIT_ENGINE_REVIEW.md Research Question #0 — measure stop/target/trailing/
time-exit impact on expectancy by strategy type, empirically (non-prescriptive).
"""

import statistics

import pytest

from validation.archetype_study import (
    ArchetypeMetrics,
    ArchetypeReport,
    ArchetypeStudy,
    ArchetypeTradeRecord,
)


def _rec(setup_type, exit_style, r, regime="TRENDING", mae=-0.5, mfe=1.2):
    return ArchetypeTradeRecord(
        setup_type=setup_type, exit_style=exit_style, r_multiple=r,
        mae_r=mae, mfe_r=mfe, regime=regime,
    )


def test_archetype_grouping_by_key():
    records = [
        _rec("trend", "trailing", 2.0),
        _rec("trend", "stop_only", -1.0),
        _rec("mean_reversion", "fixed_target", 0.7),
    ]
    report = ArchetypeStudy.run(records)
    assert isinstance(report, ArchetypeReport)
    assert set(report.by_key) == {
        ("trend", "trailing"),
        ("trend", "stop_only"),
        ("mean_reversion", "fixed_target"),
    }


def test_archetype_grouping_by_regime():
    records = [
        _rec("trend", "trailing", 2.0, regime="TRENDING"),
        _rec("trend", "trailing", -1.0, regime="RANGE"),
    ]
    report = ArchetypeStudy.run(records)
    assert ("trend", "trailing", "TRENDING") in report.by_regime
    assert ("trend", "trailing", "RANGE") in report.by_regime
    assert report.by_regime[("trend", "trailing", "TRENDING")].n == 1


def test_archetype_empty_input_returns_empty_dicts():
    """Failure-safe: no journal data -> empty report (gate treats as inconclusive)."""
    report = ArchetypeStudy.run([])
    assert report.by_key == {}
    assert report.by_regime == {}


def test_archetype_win_rate_formula():
    records = [_rec("trend", "trailing", r) for r in (2.0, 3.0, -1.0, -1.0)]
    metrics = ArchetypeStudy.run(records).by_key[("trend", "trailing")]
    assert metrics.n == 4
    assert metrics.win_rate == pytest.approx(2 / 4)


def test_archetype_avg_r_and_net_ev_equal_sample_mean():
    rs = [2.0, 3.0, -1.0, -1.0]
    metrics = ArchetypeStudy.run([_rec("trend", "trailing", r) for r in rs]).by_key[("trend", "trailing")]
    assert metrics.avg_r == pytest.approx(statistics.mean(rs))
    # net_ev_r is the gross expectancy from realized R == the sample mean.
    assert metrics.net_ev_r == pytest.approx(metrics.avg_r)


def test_archetype_mae_mfe_aggregates():
    records = [
        _rec("trend", "trailing", 2.0, mae=-0.3, mfe=1.0),
        _rec("trend", "trailing", -1.0, mae=-0.9, mfe=0.4),
    ]
    metrics = ArchetypeStudy.run(records).by_key[("trend", "trailing")]
    assert metrics.avg_mae_r == pytest.approx(statistics.mean([-0.3, -0.9]))
    assert metrics.median_mfe_r == pytest.approx(statistics.median([1.0, 0.4]))
    assert isinstance(metrics, ArchetypeMetrics)
