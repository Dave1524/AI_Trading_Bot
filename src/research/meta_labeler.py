"""Logistic-regression meta-labeler (RESEARCH-001 §3 S3, §8).

Research-only (§9). The secondary model: learns ``P(y=1)`` — the probability the primary signal
clears the 12 bps round trip *net* — from the price-derivable feature matrix (``meta_features``).
Direction is never the model's job (§4); it scores only whether the gross edge is worth the bet.

**Why a from-scratch logistic regression, not scikit-learn/lightgbm (§8 deviation):** the ML
toolchain is research-only (``requirements-research.txt``) and absent from the gate venv, so a
sklearn model could never be exercised by ``make test-hl`` — defeating the gate. ``numpy`` IS a
live dep, so this keeps the spike gate-verifiable while sitting behind a ``fit`` / ``predict_proba``
interface a gradient-boosted model drops into on a research workstation later (Phase 1).

Deterministic by construction — zero-initialised weights, fixed-iteration full-batch gradient
descent, train-only standardisation — so each CPCV fold is reproducible and the DSR honest.
"""

from __future__ import annotations

import numpy as np

_EPS = 1e-12
_SIGMOID_CLIP = 60.0  # |z| beyond this saturates exp() — clip for numerical stability


class MetaLabeler:
    """A standardise-then-logistic-regression classifier over the price feature matrix."""

    def __init__(self, *, l2: float = 1.0, lr: float = 0.1, n_iter: int = 200) -> None:
        self._l2 = float(l2)
        self._lr = float(lr)
        self._n_iter = int(n_iter)
        self._mean: np.ndarray | None = None
        self._std: np.ndarray | None = None
        self._w: np.ndarray | None = None  # None = degenerate single-class fit → predict prior
        self._b: float = 0.0
        self._prior: float = 0.5

    def fit(self, X: object, y: object) -> "MetaLabeler":
        """Fit on a feature matrix ``X`` and binary labels ``y`` (standardised on this split only)."""
        xa = np.asarray(X, dtype=float)
        ya = np.asarray(y, dtype=float).ravel()
        self._prior = float(ya.mean()) if ya.size else 0.5
        if _is_single_class(ya):
            self._w = None
            return self
        self._fit_gd(self._standardise_fit(xa), ya)
        return self

    def predict_proba(self, X: object) -> list[float]:
        """Return ``P(y=1)`` ∈ [0, 1] per row; the class prior if the fit was single-class."""
        xa = np.asarray(X, dtype=float)
        if self._w is None or self._mean is None or self._std is None:
            return [self._prior] * len(xa)
        z = ((xa - self._mean) / self._std) @ self._w + self._b
        return _sigmoid(z).tolist()

    def _standardise_fit(self, x: np.ndarray) -> np.ndarray:
        self._mean = x.mean(axis=0)
        std = x.std(axis=0)
        self._std = np.where(std < _EPS, 1.0, std)  # constant column → leave unscaled
        return (x - self._mean) / self._std

    def _fit_gd(self, x: np.ndarray, y: np.ndarray) -> None:
        n, d = x.shape
        w = np.zeros(d)
        b = 0.0
        for _ in range(self._n_iter):
            err = _sigmoid(x @ w + b) - y
            w -= self._lr * (x.T @ err / n + self._l2 * w / n)
            b -= self._lr * float(err.mean())
        self._w = w
        self._b = b


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -_SIGMOID_CLIP, _SIGMOID_CLIP)))


def _is_single_class(y: np.ndarray) -> bool:
    return y.size == 0 or float(y.min()) == float(y.max())
