"""Unit tests for LearnerWeights contract (SPEC-006)."""

import pytest

from contracts import LearnerWeights, WEIGHT_TA, WEIGHT_NARRATIVE, WEIGHT_LEARNER, WEIGHT_KEYS


def test_learner_weights_to_redis_hash():
    w = LearnerWeights(ta=0.9, narrative=0.1, learner=0.05)
    h = w.to_redis_hash()
    assert h[WEIGHT_TA] == "0.9"
    assert h[WEIGHT_NARRATIVE] == "0.1"
    assert h[WEIGHT_LEARNER] == "0.05"
    assert set(h.keys()) == set(WEIGHT_KEYS)


def test_learner_weights_from_redis_hash():
    h = {"ta": "0.8", "narrative": "0.2", "learner": "0.1"}
    w = LearnerWeights.from_redis_hash(h)
    assert w.ta == 0.8
    assert w.narrative == 0.2
    assert w.learner == 0.1


def test_learner_weights_from_redis_hash_partial():
    h = {}
    w = LearnerWeights.from_redis_hash(h)
    assert w.ta == 1.0
    assert w.narrative == 0.0
    assert w.learner == 0.0
