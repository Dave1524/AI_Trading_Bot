"""Pre-live go/no-go gate (SPEC-009 S11.1 + S11.2).

Rule-based, pure (AC-13). Combines the Monte-Carlo ruin result and the
walk-forward out-of-sample folds into a single approve/reject decision with
human-readable reasons. The thresholds are the SPEC-009 acceptance criteria,
which are STRICTER than the Story-08 brief body proposed:

  Ruin (S11.2):  P(dd>10%) < 0.05  AND  P(dd>20%) < 0.01  AND  P(ruin@50%) < 0.001
  Walk-forward (S11.1):  >= 3 valid OOS folds  AND  positive net expectancy in
                         ALL of them (the brief's 60%-of-windows rule is rejected
                         here: "a single OOS fold with E < 0 is a failing result").

The archetype study is advisory only: an empty study (no journal data) is logged
as inconclusive and does NOT block the gate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - type hints only
    from validation.archetype_study import ArchetypeReport
    from validation.monte_carlo import MCResult
    from validation.walk_forward import WalkForwardWindow


@dataclass(frozen=True)
class GateDecision:
    """Pre-live verdict. ``reasons`` is always populated (pass and fail)."""

    approved: bool
    reasons: list[str]


class PreLiveGate:
    """SPEC-009 S11 pre-live gate. Reject closed unless every criterion passes."""

    def __init__(
        self,
        max_ruin_10pct: float = 0.05,
        max_ruin_20pct: float = 0.01,
        max_ruin_50pct: float = 0.001,
        min_passing_windows_frac: float = 1.0,
        min_windows: int = 3,
    ) -> None:
        self._max_ruin_10pct = max_ruin_10pct
        self._max_ruin_20pct = max_ruin_20pct
        self._max_ruin_50pct = max_ruin_50pct
        self._min_passing_windows_frac = min_passing_windows_frac
        self._min_windows = min_windows

    def evaluate(
        self,
        mc_result: "MCResult",
        wf_results: list["WalkForwardWindow"],
        archetype_report: "ArchetypeReport",
    ) -> GateDecision:
        reasons: list[str] = []
        ruin_ok = self._check_ruin(mc_result, reasons)
        wf_ok = self._check_walk_forward(wf_results, reasons)
        _note_archetype(archetype_report, reasons)
        return GateDecision(approved=ruin_ok and wf_ok, reasons=reasons)

    def _check_ruin(self, mc: "MCResult", reasons: list[str]) -> bool:
        checks = [
            ("P(dd>10%)", mc.p_ruin_10pct, self._max_ruin_10pct),
            ("P(dd>20%)", mc.p_ruin_20pct, self._max_ruin_20pct),
            ("P(ruin@50%)", mc.p_ruin_50pct, self._max_ruin_50pct),
        ]
        ok = True
        for label, value, limit in checks:
            passed = value <= limit
            ok = ok and passed
            reasons.append(
                f"{'PASS' if passed else 'FAIL'} ruin {label}={value:.4f} "
                f"{'<=' if passed else '>'} {limit}"
            )
        return ok

    def _check_walk_forward(self, wf_results: list["WalkForwardWindow"], reasons: list[str]) -> bool:
        valid = [w for w in wf_results if not w.skipped]
        n_valid = len(valid)
        if n_valid < self._min_windows:
            reasons.append(
                f"FAIL walk-forward: {n_valid} valid OOS folds < required {self._min_windows} "
                f"(SPEC-009 S11.1) — insufficient data to certify"
            )
            return False
        n_passing = sum(1 for w in valid if w.out_of_sample_metrics.get("net_ev_r", 0.0) > 0)
        frac = n_passing / n_valid
        passed = frac >= self._min_passing_windows_frac
        reasons.append(
            f"{'PASS' if passed else 'FAIL'} walk-forward: {n_passing}/{n_valid} OOS folds "
            f"net-positive (need >= {self._min_passing_windows_frac:.0%})"
        )
        return passed


def _note_archetype(archetype_report: "ArchetypeReport", reasons: list[str]) -> None:
    if not archetype_report.by_key:
        reasons.append("WARN archetype study inconclusive (no journal data) — advisory, not blocking")
