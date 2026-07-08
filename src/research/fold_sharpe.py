"""Per-fold OOS Sharpe glue — the value a §7 experiment-registry row stores per CPCV fold.

Research-only (RESEARCH-001 §9). Slices a per-trade net-R sequence by a
``CPCVFold.test_indices`` and computes that fold's per-trade Sharpe via
``deflated_sharpe.sharpe_ratio`` — pure, stdlib-only, no I/O.
"""

from __future__ import annotations

from collections.abc import Sequence

from research.cpcv import CPCVFold
from research.deflated_sharpe import sharpe_ratio


def fold_sharpe(net_r: Sequence[float], fold: CPCVFold) -> float | None:
    """The fold's OOS Sharpe: ``sharpe_ratio`` over the test-index slice of ``net_r``.

    Degenerate slices (fewer than two trades, zero variance) return ``None``, exactly
    like ``sharpe_ratio`` on the same slice.
    """
    return sharpe_ratio([net_r[i] for i in fold.test_indices])
