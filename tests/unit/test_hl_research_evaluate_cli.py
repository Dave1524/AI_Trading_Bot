"""CLI tests for the meta-label CPCV evaluator — RESEARCH-001 Spike (§10).

Proves ``python -m research.evaluate_meta_label`` reads a labeled JSONL, runs the CPCV veto
report, writes a JSON report under ``data/research/``, and guards a too-small dataset. Named
``test_hl_*`` so the ``make test-hl`` gate collects it. ``tmp_path`` only — the canonical DB is
never touched.
"""

from __future__ import annotations

import json

from research import evaluate_meta_label
from research.label_row import LabeledRow
from research.label_writer import write_jsonl


def _lrow(*, good: bool, t0: int) -> LabeledRow:
    ema = 96.0 if good else 104.0
    net_r = 0.5 if good else -0.5
    return LabeledRow(
        features={"atr_1m": 2.0, "ema9_1m": ema, "ema20_1m": ema - 1.0, "vwap_1m": ema,
                  "adx_1m": 30.0 if good else 10.0, "bb_upper_1m": 106.0, "bb_lower_1m": 94.0,
                  "rel_volume_1m": 1.4, "range_pct": 0.6, "range_span_bps": 110.0},
        y=1 if good else 0, t0_ms=t0, t1_ms=t0 + 200, symbol="BTC", side="LONG",
        setup_id="hl_trend_continuation", regime="TRENDING", entry_px=100.0, stop_px=98.0,
        target_px=104.0, gross_r=net_r + 0.3, net_r=net_r, cost_r=0.3,
        exit_reason="target_hit" if good else "stop_hit", bars_held=3, complete=True,
    )


def _write_dataset(path, n_each: int = 12) -> None:
    rows = []
    for i in range(n_each):
        rows.append(_lrow(good=True, t0=(2 * i) * 1000))
        rows.append(_lrow(good=False, t0=(2 * i + 1) * 1000))
    write_jsonl(rows, path)


def test_hl_research_evaluate_cli_writes_report_and_supports_h2(tmp_path, capsys) -> None:
    labels = tmp_path / "labels.jsonl"
    out = tmp_path / "report.json"
    _write_dataset(labels)

    rc = evaluate_meta_label.main(
        ["--labels", str(labels), "--n-groups", "4", "--k", "2", "--out", str(out)]
    )

    assert rc == 0
    report = json.loads(out.read_text())
    assert report["h2_supported"] is True
    assert report["veto_expectancy"] > report["baseline_expectancy"]
    assert report["p_min"] == 0.55
    assert "H2 (this run)" in capsys.readouterr().out


def test_hl_research_evaluate_cli_guards_too_small_dataset(tmp_path) -> None:
    labels = tmp_path / "labels.jsonl"
    write_jsonl([_lrow(good=True, t0=0), _lrow(good=False, t0=1000)], labels)

    rc = evaluate_meta_label.main(["--labels", str(labels), "--n-groups", "16", "--k", "8"])

    assert rc == 1  # 2 rows < 16 groups
