"""Combinatorial Purged Cross-Validation splitter — RESEARCH-001 §6, §8 (S3 validation).

Research-only (§9): never imported by the live bot/engine. The leakage guard the meta-labeler
trains and validates under — "a primary reason ML funds fail" (§6). Pure and dependency-free:
stdlib only (``math``, ``itertools``), operating on the ``[t0_ms, t1_ms]`` label windows the
Track-A label generator already emits per row.

Protocol (López de Prado, *Advances in Financial Machine Learning* Ch. 12):
  1. Split the sample into ``n_groups`` contiguous, time-ordered groups (by ascending ``t0``).
  2. For every ``k``-of-``n_groups`` combination, the test set is the union of those groups —
     C(n_groups, k) paths (LOCKED §8: S=16, k=8 → 12,870).
  3. **Purge** every training sample whose label window overlaps a test sample's window
     (bidirectional label leakage).
  4. **Embargo** (forward-only) every training sample whose entry ``t0`` falls within
     ``embargo_ms`` after a contiguous test block — serial-correlation leakage purge misses.
     LOCKED §8: ``embargo_ms = 1.1 × vertical-barrier horizon`` (see ``embargo_ms_from_horizon``).

Returned indices reference the **original input order** — grouping sorts internally but maps
back. ``cpcv_splits`` is a lazy generator so the 12,870-path run never materializes at once.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import combinations
from math import comb

EMBARGO_MULT = 1.1  # LOCKED §8: embargo h = 1.1 × vertical-barrier horizon

__all__ = [
    "EMBARGO_MULT",
    "CPCVFold",
    "cpcv_splits",
    "embargo_ms_from_horizon",
    "num_paths",
]


@dataclass(frozen=True)
class CPCVFold:
    """One combinatorial path: a test set + its purged/embargoed training set."""

    test_indices: tuple[int, ...]   # original-input positions in the test set
    train_indices: tuple[int, ...]  # complement minus purged minus embargoed
    test_groups: tuple[int, ...]    # which of the n_groups group ids are the test set


def num_paths(n_groups: int, k: int) -> int:
    """Number of CPCV paths = C(n_groups, k). LOCKED §8: num_paths(16, 8) == 12_870."""
    return comb(n_groups, k)


def embargo_ms_from_horizon(vertical_barrier_ms: int) -> int:
    """LOCKED §8 embargo span: ``round(1.1 × vertical-barrier horizon)`` in ms."""
    return round(EMBARGO_MULT * vertical_barrier_ms)


def cpcv_splits(
    windows: Sequence[tuple[int, int]],
    *,
    n_groups: int = 16,
    k: int = 8,
    embargo_ms: int = 0,
) -> Iterator[CPCVFold]:
    """Yield every C(n_groups, k) purged + embargoed train/test fold over the label windows.

    ``windows`` are ``(t0_ms, t1_ms)`` pairs in row order (decoupled from ``LabeledRow`` so the
    splitter stays a pure leakage-geometry function). Raises ``ValueError`` for ``n_groups < 2``,
    ``k`` outside ``[1, n_groups)``, ``n_groups > len(windows)``, or empty ``windows``.
    """
    _validate(windows, n_groups, k)
    group_of = _assign_groups(windows, n_groups)
    members = _group_members(group_of, n_groups)
    spans = [_span(windows, members[g]) for g in range(n_groups)]

    for test_groups in combinations(range(n_groups), k):
        yield _build_fold(windows, members, spans, test_groups, embargo_ms)


def _validate(windows: Sequence[tuple[int, int]], n_groups: int, k: int) -> None:
    if not windows:
        raise ValueError("windows must be non-empty")
    if n_groups < 2:
        raise ValueError("n_groups must be >= 2")
    if not 1 <= k < n_groups:
        raise ValueError("k must satisfy 1 <= k < n_groups")
    if n_groups > len(windows):
        raise ValueError("n_groups must be <= len(windows)")


def _assign_groups(windows: Sequence[tuple[int, int]], n_groups: int) -> list[int]:
    """Map each original index to a contiguous time-ordered group (sizes differ by ≤ 1)."""
    order = sorted(range(len(windows)), key=lambda i: (windows[i][0], windows[i][1]))
    base, remainder = divmod(len(windows), n_groups)
    group_of = [0] * len(windows)
    cursor = 0
    for g in range(n_groups):
        size = base + (1 if g < remainder else 0)
        for i in order[cursor : cursor + size]:
            group_of[i] = g
        cursor += size
    return group_of


def _group_members(group_of: list[int], n_groups: int) -> list[tuple[int, ...]]:
    members: list[list[int]] = [[] for _ in range(n_groups)]
    for i, g in enumerate(group_of):
        members[g].append(i)
    return [tuple(m) for m in members]


def _span(windows: Sequence[tuple[int, int]], indices: tuple[int, ...]) -> tuple[int, int]:
    """The (min t0, max t1) envelope of a contiguous time group."""
    t0 = min(windows[i][0] for i in indices)
    t1 = max(windows[i][1] for i in indices)
    return t0, t1


def _build_fold(
    windows: Sequence[tuple[int, int]],
    members: list[tuple[int, ...]],
    spans: list[tuple[int, int]],
    test_groups: tuple[int, ...],
    embargo_ms: int,
) -> CPCVFold:
    test_set = frozenset(test_groups)
    test_spans = [spans[g] for g in test_groups]
    embargo_ends = _embargo_ends(test_groups, spans, embargo_ms)

    test_indices = tuple(sorted(i for g in test_groups for i in members[g]))
    train_indices = tuple(
        i
        for g in range(len(members))
        if g not in test_set
        for i in members[g]
        if _is_train_sample(windows[i], test_spans, embargo_ends)
    )
    return CPCVFold(test_indices=test_indices, train_indices=train_indices, test_groups=test_groups)


def _embargo_ends(
    test_groups: tuple[int, ...], spans: list[tuple[int, int]], embargo_ms: int
) -> list[tuple[int, int]]:
    """Per contiguous test-group block: (block_end_t1, block_end_t1 + embargo_ms]."""
    if embargo_ms <= 0:
        return []
    ends: list[tuple[int, int]] = []
    for block in _contiguous_blocks(test_groups):
        block_end = max(spans[g][1] for g in block)
        ends.append((block_end, block_end + embargo_ms))
    return ends


def _contiguous_blocks(test_groups: tuple[int, ...]) -> Iterator[list[int]]:
    """Split sorted group ids into maximal runs of consecutive ids."""
    block: list[int] = []
    for g in test_groups:
        if block and g != block[-1] + 1:
            yield block
            block = []
        block.append(g)
    if block:
        yield block


def _is_train_sample(
    window: tuple[int, int],
    test_spans: list[tuple[int, int]],
    embargo_ends: list[tuple[int, int]],
) -> bool:
    t0, t1 = window
    if any(_overlaps((t0, t1), span) for span in test_spans):
        return False  # purged: label window overlaps a test span
    if any(lo < t0 <= hi for lo, hi in embargo_ends):
        return False  # embargoed: entry falls in a post-block tail
    return True


def _overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]
