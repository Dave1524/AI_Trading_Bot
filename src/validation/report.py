"""Serialize the pre-live validation results to disk + the RunStore (SPEC-009 S11).

Writes ``run_summary.json`` (gate decision, Monte-Carlo ruin, per-window walk-forward
metrics, per-archetype expectancy) and ``equity_curve.csv`` (a representative
simulated equity path under the measured edge) to the output directory, and records
a run row via ``RunStore`` for the pre-live audit trail. Pure-Python; no Redis.
"""

from __future__ import annotations

import csv
import json
import os
import random
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - type hints only
    from storage.run_store import RunStore
    from validation.archetype_study import ArchetypeReport
    from validation.gate import GateDecision
    from validation.monte_carlo import MCResult
    from validation.walk_forward import WalkForwardWindow

_EQUITY_SEED = 12345


@dataclass
class ReportPaths:
    summary_json: str
    equity_csv: str
    run_id: int | None


class ReportWriter:
    """Persist validation artifacts to ``out_dir`` and (optionally) ``RunStore``."""

    def __init__(self, run_store: "RunStore | None" = None) -> None:
        self._run_store = run_store

    def write(
        self,
        out_dir: str,
        mc_result: "MCResult",
        wf_results: list["WalkForwardWindow"],
        archetype_report: "ArchetypeReport",
        gate_decision: "GateDecision",
        config_snapshot: dict,
        code_version: str = "unknown",
        data_hash: str = "",
    ) -> ReportPaths:
        os.makedirs(out_dir, exist_ok=True)
        summary = _build_summary(mc_result, wf_results, archetype_report, gate_decision)
        summary_path = os.path.join(out_dir, "run_summary.json")
        equity_path = os.path.join(out_dir, "equity_curve.csv")

        with open(summary_path, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2)
        _write_equity_csv(equity_path, mc_result)

        run_id = self._persist(summary["run_metrics"], config_snapshot, code_version, data_hash, equity_path)
        return ReportPaths(summary_json=summary_path, equity_csv=equity_path, run_id=run_id)

    def _persist(self, run_metrics, config_snapshot, code_version, data_hash, equity_path) -> int | None:
        if self._run_store is None:
            return None
        run_id = self._run_store.start_run(config_snapshot, code_version, data_hash)
        self._run_store.end_run(run_id, run_metrics, equity_path)
        return run_id


def _build_summary(mc_result, wf_results, archetype_report, gate_decision) -> dict:
    valid = [w for w in wf_results if not w.skipped]
    avg_net_ev_r = (
        sum(w.out_of_sample_metrics.get("net_ev_r", 0.0) for w in valid) / len(valid)
        if valid else 0.0
    )
    run_metrics = {
        "gate_approved": gate_decision.approved,
        "p_ruin_10pct": mc_result.p_ruin_10pct,
        "p_ruin_20pct": mc_result.p_ruin_20pct,
        "p_ruin_50pct": mc_result.p_ruin_50pct,
        "ev_per_trade_r": mc_result.ev_per_trade_r,
        "n_windows": len(wf_results),
        "n_valid_windows": len(valid),
        "avg_net_ev_r": avg_net_ev_r,
    }
    return {
        "run_metrics": run_metrics,
        "gate": {"approved": gate_decision.approved, "reasons": gate_decision.reasons},
        "monte_carlo": asdict(mc_result),
        "walk_forward": [_window_dict(w) for w in wf_results],
        "archetype": {
            "by_key": {_join(k): asdict(v) for k, v in archetype_report.by_key.items()},
            "by_regime": {_join(k): asdict(v) for k, v in archetype_report.by_regime.items()},
        },
    }


def _window_dict(window) -> dict:
    return {
        "in_sample_start": window.in_sample_start.isoformat(),
        "in_sample_end": window.in_sample_end.isoformat(),
        "out_of_sample_start": window.out_of_sample_start.isoformat(),
        "out_of_sample_end": window.out_of_sample_end.isoformat(),
        "skipped": window.skipped,
        "in_sample_metrics": window.in_sample_metrics,
        "out_of_sample_metrics": window.out_of_sample_metrics,
    }


def _join(key: tuple) -> str:
    return "|".join(key)


def _write_equity_csv(path: str, mc_result) -> None:
    """One representative compounded equity path under the measured edge. SPEC-009 S11.2."""
    rng = random.Random(_EQUITY_SEED)
    equity = 1.0
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["trade_index", "equity"])
        writer.writerow([0, equity])
        for index in range(1, mc_result.n_trades + 1):
            won = rng.random() < mc_result.win_rate
            move = mc_result.avg_win_r if won else -mc_result.avg_loss_r
            equity *= max(1.0 + move * mc_result.risk_pct, 0.0)
            writer.writerow([index, equity])
