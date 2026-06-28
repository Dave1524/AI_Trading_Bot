"""Logistic-regression meta-labeler tests — RESEARCH-001 §3 S3, §8.

Proves the secondary model learns a separable signal, bounds ``P(y=1)`` to [0, 1], is
deterministic (reproducible CPCV folds), and degrades to the class prior on a single-class fold
instead of crashing. numpy is a live dep; no sklearn/lightgbm. Named ``test_hl_*`` so the
``make test-hl`` gate collects it.
"""

from __future__ import annotations

from research.meta_labeler import MetaLabeler

# Two linearly-separable clusters in a 2-feature space.
_POS = [[2.0, 1.0], [2.5, 1.2], [1.8, 0.9], [2.2, 1.1], [2.4, 1.3]]
_NEG = [[-2.0, -1.0], [-2.5, -1.2], [-1.8, -0.9], [-2.2, -1.1], [-2.4, -1.3]]
_X = _POS + _NEG
_Y = [1] * len(_POS) + [0] * len(_NEG)


def test_hl_research_meta_labeler_learns_separable_signal() -> None:
    model = MetaLabeler().fit(_X, _Y)
    pos_proba = model.predict_proba(_POS)
    neg_proba = model.predict_proba(_NEG)
    assert all(p > 0.5 for p in pos_proba)
    assert all(p < 0.5 for p in neg_proba)


def test_hl_research_meta_labeler_proba_is_bounded() -> None:
    proba = MetaLabeler().fit(_X, _Y).predict_proba(_X + [[0.0, 0.0]])
    assert all(0.0 <= p <= 1.0 for p in proba)


def test_hl_research_meta_labeler_is_deterministic() -> None:
    a = MetaLabeler().fit(_X, _Y).predict_proba(_X)
    b = MetaLabeler().fit(_X, _Y).predict_proba(_X)
    assert a == b


def test_hl_research_meta_labeler_single_class_falls_back_to_prior() -> None:
    all_ones = MetaLabeler().fit(_X, [1] * len(_X)).predict_proba(_X)
    all_zeros = MetaLabeler().fit(_X, [0] * len(_X)).predict_proba(_X)
    assert all_ones == [1.0] * len(_X)   # prior = mean(y) = 1.0
    assert all_zeros == [0.0] * len(_X)  # prior = 0.0


def test_hl_research_meta_labeler_constant_feature_does_not_divide_by_zero() -> None:
    x = [[1.0, 5.0], [2.0, 5.0], [3.0, 5.0], [4.0, 5.0]]  # column 1 is constant
    proba = MetaLabeler().fit(x, [0, 0, 1, 1]).predict_proba(x)
    assert all(0.0 <= p <= 1.0 for p in proba)


def test_hl_research_meta_labeler_empty_fit_returns_prior() -> None:
    assert MetaLabeler().fit([], []).predict_proba([[1.0, 2.0]]) == [0.5]
