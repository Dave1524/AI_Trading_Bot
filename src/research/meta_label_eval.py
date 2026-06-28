"""CPCV out-of-sample evaluation + the H2 veto report (RESEARCH-001 §5, §6, §10).

Research-only (§9). Ties the meta-labeler to the shipped CPCV splitter and answers the spike's
governing question H2: *does vetoing the trades the model scores at or below ``p_min`` lift the
net-of-fee expectancy of the book?*

  - ``cpcv_oos_proba`` — for every combinatorial fold, fit a FRESH ``MetaLabeler`` on the
    purged+embargoed train rows and predict the held-out test rows; average each row's probability
    over the folds that test it → one strictly out-of-sample ``P(y=1)`` per row. Purge + embargo
    come entirely from ``research.cpcv`` (the leakage guard, §6) — no re-implementation here.
  - ``veto_report`` — apply the LOCKED ``p_min=0.55`` floor (``P ≤ p_min`` → veto / size 0) and
    compare net-of-fee ``E[net_r]`` of the unfiltered baseline vs the post-veto (taken) population.
    A positive ``lift`` is the computed H2 verdict.

Performance: features and labels are pre-converted to numpy arrays once so per-fold indexing is
fast fancy-indexing rather than Python list comprehensions. Folds are evaluated in parallel via
a bounded ``ThreadPoolExecutor``; numpy matrix ops release the GIL so threads run truly in
parallel. Results are collected in submission order so floating-point sums are reproducible.
"""

from __future__ import annotations

import itertools
import os
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from research.cpcv import cpcv_splits, embargo_ms_from_horizon
from research.label_row import LabeledRow
from research.meta_features import vectorize_row
from research.meta_labeler import MetaLabeler

DEFAULT_P_MIN = 0.55  # LOCKED §8 confidence floor (veto)
_DEFAULT_N_GROUPS = 16  # LOCKED §8 S = 16
_DEFAULT_K = 8          # LOCKED §8 k = S/2
_CHUNK_MULT = 4         # in-flight folds per worker thread


def cpcv_oos_proba(
    rows: list[LabeledRow],
    *,
    n_groups: int = _DEFAULT_N_GROUPS,
    k: int = _DEFAULT_K,
    embargo_ms: int | None = None,
    model_factory: object = MetaLabeler,
) -> list[float | None]:
    """One averaged out-of-sample ``P(y=1)`` per row over every C(n_groups, k) CPCV path.

    ``embargo_ms`` defaults to ``1.1 ×`` the widest label horizon in the dataset (§8). A row that
    no fold can predict (empty train fold) stays ``None``. ``model_factory`` is the zero-arg model
    constructor — defaulted to ``MetaLabeler`` so a gradient-boosted model can swap in later.
    """
    windows = [(r.t0_ms, r.t1_ms) for r in rows]
    X_all = np.array([vectorize_row(r) for r in rows])
    y_all = np.array([r.y for r in rows], dtype=float)
    span = embargo_ms if embargo_ms is not None else _default_embargo_ms(windows)

    sums = [0.0] * len(rows)
    counts = [0] * len(rows)

    def _eval_fold(fold: object) -> tuple[tuple[int, ...], list[float]]:
        train_idx = fold.train_indices  # type: ignore[attr-defined]
        test_idx = fold.test_indices    # type: ignore[attr-defined]
        if not train_idx:
            return test_idx, []
        train = np.fromiter(train_idx, dtype=np.intp, count=len(train_idx))
        test = np.fromiter(test_idx, dtype=np.intp, count=len(test_idx))
        model = model_factory().fit(X_all[train], y_all[train])
        return test_idx, model.predict_proba(X_all[test])

    n_workers = max(1, os.cpu_count() or 1)
    chunk = n_workers * _CHUNK_MULT
    gen = cpcv_splits(windows, n_groups=n_groups, k=k, embargo_ms=span)

    with ThreadPoolExecutor(max_workers=n_workers) as pool:
        q: deque[Future[tuple[tuple[int, ...], list[float]]]] = deque(
            pool.submit(_eval_fold, f) for f in itertools.islice(gen, chunk)
        )
        for fold in gen:
            _drain(q.popleft(), sums, counts)
            q.append(pool.submit(_eval_fold, fold))
        while q:
            _drain(q.popleft(), sums, counts)

    return [sums[i] / counts[i] if counts[i] else None for i in range(len(rows))]


@dataclass(frozen=True)
class VetoReport:
    """The H2 verdict: net-of-fee expectancy with vs without the ``p_min`` veto."""

    p_min: float
    n_total: int                 # rows with an OOS probability (evaluable)
    n_taken: int                 # rows whose OOS P > p_min (sized)
    n_vetoed: int                # rows vetoed to size 0
    baseline_expectancy: float   # mean net_r over ALL evaluable rows
    veto_expectancy: float       # mean net_r over taken rows
    lift: float                  # veto_expectancy - baseline_expectancy (H2: > 0)
    win_rate_baseline: float     # mean y over evaluable rows
    win_rate_veto: float         # mean y over taken rows

    @property
    def h2_supported(self) -> bool:
        """H2 holds for this run iff the veto lifts net-of-fee expectancy."""
        return self.lift > 0.0

    def to_dict(self) -> dict:
        return {
            "p_min": self.p_min,
            "n_total": self.n_total,
            "n_taken": self.n_taken,
            "n_vetoed": self.n_vetoed,
            "baseline_expectancy": self.baseline_expectancy,
            "veto_expectancy": self.veto_expectancy,
            "lift": self.lift,
            "win_rate_baseline": self.win_rate_baseline,
            "win_rate_veto": self.win_rate_veto,
            "h2_supported": self.h2_supported,
        }


def veto_report(
    rows: list[LabeledRow],
    oos_proba: list[float | None],
    *,
    p_min: float = DEFAULT_P_MIN,
) -> VetoReport:
    """Compare net-of-fee expectancy with vs without the ``p_min`` veto on OOS probabilities."""
    evaluable = [(r, p) for r, p in zip(rows, oos_proba) if p is not None]
    taken = [r for r, p in evaluable if p > p_min]
    all_rows = [r for r, _ in evaluable]
    baseline = _mean([r.net_r for r in all_rows])
    veto_exp = _mean([r.net_r for r in taken])
    return VetoReport(
        p_min=p_min,
        n_total=len(all_rows),
        n_taken=len(taken),
        n_vetoed=len(all_rows) - len(taken),
        baseline_expectancy=baseline,
        veto_expectancy=veto_exp,
        lift=veto_exp - baseline,
        win_rate_baseline=_mean([float(r.y) for r in all_rows]),
        win_rate_veto=_mean([float(r.y) for r in taken]),
    )


def _drain(
    future: Future[tuple[tuple[int, ...], list[float]]],
    sums: list[float],
    counts: list[int],
) -> None:
    test_idx, probs = future.result()
    for i, p in zip(test_idx, probs):
        sums[i] += p
        counts[i] += 1


def _default_embargo_ms(windows: list[tuple[int, int]]) -> int:
    horizon = max((t1 - t0 for t0, t1 in windows), default=0)
    return embargo_ms_from_horizon(horizon)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0
