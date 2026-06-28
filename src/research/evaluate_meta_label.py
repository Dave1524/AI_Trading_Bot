"""CLI: evaluate the meta-labeler under CPCV and print the H2 veto report (RESEARCH-001 Spike).

Research-only (§9). Lives under ``src/research/`` — NOT ``scripts/`` — because the isolation test
forbids ``scripts/`` from importing ``research``. Reads a labeled JSONL (produced by
``research.generate_labels``), runs the CPCV out-of-sample meta-labeler, applies the LOCKED
``p_min=0.55`` veto, and reports whether the veto lifts net-of-fee expectancy (H2)::

    PYTHONPATH=src python -m research.evaluate_meta_label \\
        --labels data/research/labels_trackB.jsonl --p-min 0.55 \\
        --out data/research/meta_label_report.json

The canonical ``data/hl_trading.db`` is never touched — the only output is the JSON report.
The LOCKED defaults (S=16, k=8 → 12,870 paths) are a deliberately heavy real run; lower
``--n-groups`` / ``--k`` for a quick smoke over a small dataset.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.label_reader import read_jsonl
from research.meta_label_eval import (
    DEFAULT_P_MIN,
    VetoReport,
    cpcv_oos_proba,
    veto_report,
)

_DEFAULT_N_GROUPS = 16
_DEFAULT_K = 8


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    rows = read_jsonl(args.labels)
    if len(rows) < args.n_groups:
        print(f"ERROR: {len(rows)} labeled rows < --n-groups {args.n_groups}; widen the dataset.")
        return 1
    proba = cpcv_oos_proba(rows, n_groups=args.n_groups, k=args.k)
    report = veto_report(rows, proba, p_min=args.p_min)
    if args.out:
        _write_report(args.out, report)
    print(_summary(args, len(rows), report))
    return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="RESEARCH-001 Spike: CPCV meta-labeler + H2 net-of-fee veto report."
    )
    parser.add_argument("--labels", required=True, help="labeled JSONL (research.generate_labels output)")
    parser.add_argument("--n-groups", type=int, default=_DEFAULT_N_GROUPS, help="CPCV groups S (LOCKED 16)")
    parser.add_argument("--k", type=int, default=_DEFAULT_K, help="CPCV test-group count (LOCKED 8)")
    parser.add_argument("--p-min", type=float, default=DEFAULT_P_MIN, help="veto confidence floor (LOCKED 0.55)")
    parser.add_argument("--out", default=None, help="optional JSON report path under data/research/")
    return parser.parse_args(argv)


def _write_report(out: str, report: VetoReport) -> None:
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")


def _summary(args: argparse.Namespace, n_rows: int, report: VetoReport) -> str:
    verdict = "YES — veto LIFTS net-of-fee expectancy" if report.h2_supported else "NO — veto does NOT lift"
    return (
        f"Meta-label CPCV eval  labels={args.labels}  rows={n_rows}  "
        f"paths=C({args.n_groups},{args.k})  p_min={report.p_min}\n"
        f"  evaluable rows:     {report.n_total}  (taken {report.n_taken} / vetoed {report.n_vetoed})\n"
        f"  E[net_r] baseline:  {report.baseline_expectancy:+.4f} R  "
        f"(win-rate {report.win_rate_baseline:.1%})\n"
        f"  E[net_r] post-veto: {report.veto_expectancy:+.4f} R  "
        f"(win-rate {report.win_rate_veto:.1%})\n"
        f"  lift:               {report.lift:+.4f} R\n"
        f"  H2 (this run):      {verdict}"
    )


if __name__ == "__main__":
    raise SystemExit(main())
