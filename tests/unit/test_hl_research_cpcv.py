"""Combinatorial Purged Cross-Validation splitter tests — RESEARCH-001 §6, §8.

Proves the pure CPCV splitter the meta-labeler validates under: contiguous time-ordered
groups, every k-of-S test combination, purge of train samples whose label window overlaps
a test window, and a forward embargo after each contiguous test block. The splitter is the
leakage guard ("a primary reason ML funds fail", §6). Pure + dependency-free — synthetic
``[t0_ms, t1_ms]`` windows prove correctness, no dataset or ML deps.

Named ``test_hl_*`` so the ``make test-hl`` ``-k "test_hl"`` gate collects it.

Group geometry used throughout: windows are passed pre-sorted by ``t0_ms`` so the group ids
(0..n_groups-1) line up with input order, keeping the fixtures readable.
"""

from __future__ import annotations

from math import comb

import pytest

from research.cpcv import (
    EMBARGO_MULT,
    CPCVFold,
    cpcv_splits,
    embargo_ms_from_horizon,
    num_paths,
)

# (t0_ms, t1_ms) windows, sorted by t0. Two per group at n_groups=3 → groups {0,1},{2,3},{4,5}.
_DISJOINT_WINDOWS = [
    (0, 50),     # idx0 group0
    (100, 150),  # idx1 group0
    (160, 210),  # idx2 group1  — starts just after group0 ends (150)
    (400, 450),  # idx3 group1
    (800, 850),  # idx4 group2
    (900, 950),  # idx5 group2
]

# A long train window (idx0) that straddles into group1's test span → must be purged.
_OVERLAP_WINDOWS = [
    (0, 1000),   # idx0 group0 — overlaps group1's (200,350) envelope
    (100, 150),  # idx1 group0 — disjoint from group1 → retained
    (200, 250),  # idx2 group1
    (300, 350),  # idx3 group1
]


def _folds(windows, **kw) -> list[CPCVFold]:
    return list(cpcv_splits(windows, **kw))


def _fold_with_test_groups(folds: list[CPCVFold], groups: tuple[int, ...]) -> CPCVFold:
    return next(f for f in folds if f.test_groups == groups)


# ── AC2 path count ────────────────────────────────────────────────────────────


def test_hl_research_cpcv_path_count() -> None:
    """C(4,2)=6 folds, each test set = union of its 2 groups, every combo once."""
    windows = [(i * 100, i * 100 + 10) for i in range(8)]  # 8 windows, 4 groups of 2
    folds = _folds(windows, n_groups=4, k=2, embargo_ms=0)

    assert len(folds) == comb(4, 2) == 6
    test_group_sets = {f.test_groups for f in folds}
    assert test_group_sets == {(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)}


def test_hl_research_cpcv_locked_path_count() -> None:
    """LOCKED §8: S=16, k=8 → C(16,8) = 12,870 paths."""
    assert num_paths(16, 8) == 12_870


# ── AC1 grouping ────────────────────────────────────────────────────────────


def test_hl_research_cpcv_groups_contiguous_and_balanced() -> None:
    """7 windows / 3 groups → sizes {3,2,2} (differ by ≤1), contiguous by t0, every row placed."""
    windows = [(i * 100, i * 100 + 10) for i in range(7)]
    folds = _folds(windows, n_groups=3, k=1, embargo_ms=0)

    # test_groups=(g,) folds → each test set IS one whole group; union covers all 7 indices once.
    by_group = {f.test_groups[0]: set(f.test_indices) for f in folds}
    assert sorted(len(s) for s in by_group.values()) == [2, 2, 3]
    assert by_group[0] | by_group[1] | by_group[2] == set(range(7))
    # contiguous: group 0 holds the earliest indices, group 2 the latest
    assert by_group[0] == {0, 1, 2}
    assert by_group[2] == {5, 6}


# ── AC3 purge ────────────────────────────────────────────────────────────────


def test_hl_research_cpcv_purges_overlapping_train() -> None:
    """A long train window overlapping the test span is purged; a disjoint one is kept."""
    folds = _folds(_OVERLAP_WINDOWS, n_groups=2, k=1, embargo_ms=0)
    fold = _fold_with_test_groups(folds, (1,))  # test = group1 = {2,3}, envelope (200,350)

    assert fold.test_indices == (2, 3)
    assert 0 not in fold.train_indices  # idx0 (0,1000) overlaps (200,350) → purged
    assert 1 in fold.train_indices      # idx1 (100,150) disjoint → kept


def test_hl_research_cpcv_keeps_disjoint_train() -> None:
    """Every train sample retained for a fold is genuinely disjoint from the test span."""
    folds = _folds(_DISJOINT_WINDOWS, n_groups=3, k=1, embargo_ms=0)
    fold = _fold_with_test_groups(folds, (0,))  # test envelope (0,150)

    # group0 = {0,1} is the test set; complement {2,3,4,5} all start after 150 → none purged
    assert fold.test_indices == (0, 1)
    assert fold.train_indices == (2, 3, 4, 5)


# ── AC4 embargo ──────────────────────────────────────────────────────────────


def test_hl_research_cpcv_embargo_drops_following() -> None:
    """A non-overlapping train sample whose t0 is inside the post-block embargo tail is dropped."""
    folds = _folds(_DISJOINT_WINDOWS, n_groups=3, k=1, embargo_ms=20)
    fold = _fold_with_test_groups(folds, (0,))  # block end t1 = 150, tail (150, 170]

    assert fold.test_indices == (0, 1)
    assert 2 not in fold.train_indices       # idx2 t0=160 ∈ (150,170] → embargoed
    assert fold.train_indices == (3, 4, 5)


def test_hl_research_cpcv_embargo_zero_is_purge_only() -> None:
    """embargo_ms=0 keeps the sample the embargo would otherwise have dropped."""
    folds = _folds(_DISJOINT_WINDOWS, n_groups=3, k=1, embargo_ms=0)
    fold = _fold_with_test_groups(folds, (0,))

    assert 2 in fold.train_indices           # no embargo → idx2 retained


def test_hl_research_cpcv_embargo_ms_from_horizon() -> None:
    """LOCKED §8 factor: embargo = round(1.1 × vertical-barrier horizon)."""
    assert EMBARGO_MULT == 1.1
    assert embargo_ms_from_horizon(10_000) == 11_000
    assert embargo_ms_from_horizon(0) == 0


# ── AC5 disjointness / original-index mapping ────────────────────────────────


def test_hl_research_cpcv_train_test_disjoint() -> None:
    """For every fold, no index is in both train and test."""
    folds = _folds(_DISJOINT_WINDOWS, n_groups=3, k=2, embargo_ms=10)

    assert len(folds) == comb(3, 2)
    for fold in folds:
        assert set(fold.test_indices).isdisjoint(fold.train_indices)
        assert fold.test_indices  # non-empty test set


def test_hl_research_cpcv_indices_are_original_positions() -> None:
    """Indices reference the ORIGINAL input order even when windows arrive unsorted."""
    # idx0 is the LATEST in time → it must land in the final group, not group 0.
    windows = [(900, 950), (0, 50), (100, 150), (200, 250)]
    folds = _folds(windows, n_groups=2, k=1, embargo_ms=0)
    fold = _fold_with_test_groups(folds, (0,))  # earliest two by t0 = idx1, idx2

    assert fold.test_indices == (1, 2)
    assert 0 in fold.train_indices  # the late sample is in the complement group


def test_hl_research_cpcv_is_deterministic() -> None:
    """Same input → identical fold sequence (test + train indices)."""
    a = _folds(_DISJOINT_WINDOWS, n_groups=3, k=2, embargo_ms=10)
    b = _folds(_DISJOINT_WINDOWS, n_groups=3, k=2, embargo_ms=10)
    assert [(f.test_indices, f.train_indices) for f in a] == [
        (f.test_indices, f.train_indices) for f in b
    ]


# ── edge cases (brief test plan §4) ──────────────────────────────────────────


def test_hl_research_cpcv_zero_width_windows() -> None:
    """Zero-width windows (t0 == t1, instantaneous labels) still partition + purge cleanly."""
    windows = [(0, 0), (10, 10), (20, 20), (30, 30)]
    folds = _folds(windows, n_groups=2, k=1, embargo_ms=0)
    fold = _fold_with_test_groups(folds, (0,))  # test span (0,10) — touch-overlap excludes train

    assert fold.test_indices == (0, 1)
    assert fold.train_indices == (2, 3)  # (20,20),(30,30) disjoint from (0,10)
    for f in folds:
        assert set(f.test_indices).isdisjoint(f.train_indices)


def test_hl_research_cpcv_duplicate_timestamps_balanced() -> None:
    """Tied t0 values still group into balanced contiguous blocks via the stable (t0,t1) sort."""
    windows = [(100, 110), (100, 120), (100, 130), (100, 140)]  # all share t0=100
    folds = _folds(windows, n_groups=2, k=1, embargo_ms=0)

    sizes = sorted(len(f.test_indices) for f in folds)
    assert sizes == [2, 2]  # 4 rows / 2 groups, balanced despite the t0 ties


# ── AC6 validation ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "n_groups, k",
    [
        (1, 1),   # n_groups < 2
        (3, 0),   # k < 1
        (3, 3),   # k >= n_groups
        (3, 4),   # k > n_groups
    ],
)
def test_hl_research_cpcv_invalid_params_raise(n_groups: int, k: int) -> None:
    windows = [(i * 100, i * 100 + 10) for i in range(6)]
    with pytest.raises(ValueError):
        _folds(windows, n_groups=n_groups, k=k)


def test_hl_research_cpcv_more_groups_than_samples_raises() -> None:
    with pytest.raises(ValueError):
        _folds([(0, 10), (20, 30)], n_groups=3, k=1)


def test_hl_research_cpcv_empty_windows_raises() -> None:
    with pytest.raises(ValueError):
        _folds([], n_groups=2, k=1)
