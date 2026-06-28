"""CPCV OOS evaluation + H2 veto report tests — RESEARCH-001 §5, §6, §10.

Two layers:
  - ``veto_report`` arithmetic on hand-set OOS probabilities (the H2 verdict math, model-free).
  - the full ``cpcv_oos_proba`` → ``veto_report`` pipeline on a synthetic dataset whose
    net-positive trades carry a learnable feature signature, asserting the LOCKED ``p_min=0.55``
    veto LIFTS net-of-fee expectancy out of sample (the spike's gate: "H2 testable; veto improves
    net-of-fee expectancy OOS").

Named ``test_hl_*`` so the ``make test-hl`` gate collects it. Synthetic rows only — no dataset.
"""

from __future__ import annotations

from research.label_row import LabeledRow
from research.meta_label_eval import cpcv_oos_proba, veto_report


def _lrow(*, good: bool, t0: int) -> LabeledRow:
    """A separable labeled entry: good = trend in the trade's favour + net-positive, bad = inverse."""
    ema = 96.0 if good else 104.0  # LONG, entry 100, atr 2 → trend feature +2 (good) / -2 (bad)
    adx = 30.0 if good else 10.0
    net_r = 0.5 if good else -0.5
    return LabeledRow(
        features={
            "atr_1m": 2.0, "ema9_1m": ema, "ema20_1m": ema - 1.0, "vwap_1m": ema, "adx_1m": adx,
            "bb_upper_1m": 106.0, "bb_lower_1m": 94.0, "rel_volume_1m": 1.4,
            "range_pct": 0.6, "range_span_bps": 110.0,
        },
        y=1 if good else 0,
        t0_ms=t0,
        t1_ms=t0 + 200,
        symbol="BTC",
        side="LONG",
        setup_id="hl_trend_continuation",
        regime="TRENDING",
        entry_px=100.0,
        stop_px=98.0,
        target_px=104.0,
        gross_r=net_r + 0.3,
        net_r=net_r,
        cost_r=0.3,
        exit_reason="target_hit" if good else "stop_hit",
        bars_held=3,
        complete=True,
    )


def _separable_dataset(n_each: int = 20) -> list[LabeledRow]:
    """Interleaved good/bad rows in ascending time so every CPCV group is class-balanced."""
    rows: list[LabeledRow] = []
    for i in range(n_each):
        rows.append(_lrow(good=True, t0=(2 * i) * 1000))
        rows.append(_lrow(good=False, t0=(2 * i + 1) * 1000))
    return rows


# ── veto_report arithmetic (model-free) ─────────────────────────────────────────


def test_hl_research_veto_report_filters_and_computes_expectancy() -> None:
    rows = [_lrow(good=True, t0=0), _lrow(good=False, t0=1000),
            _lrow(good=True, t0=2000), _lrow(good=False, t0=3000)]
    proba = [0.9, 0.2, 0.7, 0.4]  # p_min=0.55 → take rows 0 & 2 (the good ones)

    report = veto_report(rows, proba, p_min=0.55)

    assert report.n_total == 4
    assert report.n_taken == 2
    assert report.n_vetoed == 2
    assert report.baseline_expectancy == 0.0       # (0.5 - 0.5 + 0.5 - 0.5) / 4
    assert report.veto_expectancy == 0.5            # mean net_r of the two taken winners
    assert report.lift == 0.5
    assert report.win_rate_baseline == 0.5
    assert report.win_rate_veto == 1.0
    assert report.h2_supported is True


def test_hl_research_veto_report_excludes_none_proba_rows() -> None:
    rows = [_lrow(good=True, t0=0), _lrow(good=False, t0=1000)]
    report = veto_report(rows, [0.8, None], p_min=0.55)
    assert report.n_total == 1  # the None-proba row is not evaluable
    assert report.n_taken == 1


def test_hl_research_veto_report_to_dict_has_all_fields() -> None:
    report = veto_report([_lrow(good=True, t0=0)], [0.9])
    d = report.to_dict()
    assert set(d) == {
        "p_min", "n_total", "n_taken", "n_vetoed", "baseline_expectancy",
        "veto_expectancy", "lift", "win_rate_baseline", "win_rate_veto", "h2_supported",
    }


# ── full CPCV → veto pipeline (the H2 gate) ─────────────────────────────────────


def test_hl_research_cpcv_oos_proba_one_value_per_row() -> None:
    rows = _separable_dataset(n_each=10)  # 20 rows
    proba = cpcv_oos_proba(rows, n_groups=4, k=2)
    assert len(proba) == len(rows)
    assert all(p is not None and 0.0 <= p <= 1.0 for p in proba)


def test_hl_research_cpcv_oos_proba_separates_classes_out_of_sample() -> None:
    rows = _separable_dataset(n_each=20)
    proba = cpcv_oos_proba(rows, n_groups=4, k=2)
    good = [p for r, p in zip(rows, proba) if r.y == 1]
    bad = [p for r, p in zip(rows, proba) if r.y == 0]
    assert min(good) > max(bad)  # the OOS model ranks net-winners above net-losers


def test_hl_research_meta_label_veto_lifts_net_of_fee_expectancy_oos() -> None:
    """The spike gate: the p_min=0.55 veto must raise OOS net-of-fee expectancy."""
    rows = _separable_dataset(n_each=20)
    proba = cpcv_oos_proba(rows, n_groups=4, k=2)
    report = veto_report(rows, proba, p_min=0.55)

    assert report.h2_supported is True
    assert report.veto_expectancy > report.baseline_expectancy
    assert report.veto_expectancy > 0.0
    assert report.n_taken < report.n_total
    assert report.win_rate_veto > report.win_rate_baseline


def test_hl_research_cpcv_oos_proba_is_deterministic() -> None:
    rows = _separable_dataset(n_each=8)
    assert cpcv_oos_proba(rows, n_groups=4, k=2) == cpcv_oos_proba(rows, n_groups=4, k=2)
