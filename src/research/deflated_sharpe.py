"""Probabilistic & Deflated Sharpe Ratio — research-only edge-gate metrics (RESEARCH-001 §9).

Research-only: never imported by the live bot/engine. The promotion-language check the
regime-gate screen applies to each candidate gate's routed-return series. Implements the
AFML (López de Prado) family:

  - ``probabilistic_sharpe_ratio`` (PSR) — P(true SR > benchmark) given the observed SR,
    sample length, skew and kurtosis (non-normal-corrected).
  - ``expected_max_sharpe`` — the benchmark a *deflated* SR must beat: the Sharpe you'd expect
    as the maximum across ``N`` independent trials under the null (multiple-testing deflation).
  - ``deflated_sharpe_ratio`` (DSR) — PSR evaluated against that deflated benchmark.
  - ``sharpe_lower_bound`` — the one-sided confidence floor on the true SR.
  - ``min_track_record_length`` — the inverse of PSR: the minimum sample length ``n`` at which
    an ``sr`` first clears ``benchmark`` at ``confidence`` (Bailey & López de Prado MinTRL).

Per-trade Sharpe units (one return per routed trade). Pure, stdlib-only (``statistics.NormalDist``).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import NormalDist, fmean

__all__ = [
    "deflated_sharpe_ratio",
    "expected_max_sharpe",
    "min_track_record_length",
    "probabilistic_sharpe_ratio",
    "return_moments",
    "sharpe_lower_bound",
    "sharpe_ratio",
]

_EULER_MASCHERONI = 0.5772156649015329
_NORM = NormalDist()


def return_moments(returns: Sequence[float]) -> tuple[float, float, float, float] | None:
    """Return ``(mean, sample_std, skew, kurtosis)`` or ``None`` for a degenerate sample.

    Skew and (non-excess) kurtosis use population central moments; ``sample_std`` uses the
    unbiased ``ddof=1`` denominator (the Sharpe estimator's scale). ``None`` when there are
    fewer than two returns or the dispersion is zero.
    """
    n = len(returns)
    if n < 2:
        return None
    mean = fmean(returns)
    devs = [r - mean for r in returns]
    m2 = sum(d * d for d in devs) / n
    if m2 <= 0.0:
        return None
    sample_std = math.sqrt(sum(d * d for d in devs) / (n - 1))
    m3 = sum(d ** 3 for d in devs) / n
    m4 = sum(d ** 4 for d in devs) / n
    skew = m3 / m2 ** 1.5
    kurt = m4 / m2 ** 2
    return mean, sample_std, skew, kurt


def sharpe_ratio(returns: Sequence[float]) -> float | None:
    """Per-trade Sharpe ``mean / sample_std`` (``None`` for a degenerate sample)."""
    moments = return_moments(returns)
    if moments is None:
        return None
    mean, std, _, _ = moments
    return mean / std


def probabilistic_sharpe_ratio(
    sr: float, n: int, skew: float, kurt: float, *, benchmark: float = 0.0
) -> float:
    """P(true Sharpe > ``benchmark``) given observed ``sr`` over ``n`` trades (AFML PSR).

    The denominator is the non-normal standard error of the Sharpe estimator
    ``sqrt(1 - skew·sr + ((kurt - 1)/4)·sr²)``. Raises ``ValueError`` for ``n < 2``.
    """
    if n < 2:
        raise ValueError("n must be >= 2")
    se = _sharpe_se_factor(sr, skew, kurt)
    if se <= 0.0:
        return float("nan")
    z = (sr - benchmark) * math.sqrt(n - 1) / se
    return _NORM.cdf(z)


def expected_max_sharpe(sharpe_variance: float, n_trials: int) -> float:
    """Deflation benchmark: E[max Sharpe] across ``n_trials`` independent null trials (AFML).

    ``E[max] = σ_SR · ((1 - γ)·Φ⁻¹(1 - 1/N) + γ·Φ⁻¹(1 - 1/(N·e)))`` with ``γ`` the
    Euler-Mascheroni constant. Returns ``0.0`` (no deflation) for ``n_trials < 2`` or a
    non-positive Sharpe variance.
    """
    if n_trials < 2 or sharpe_variance <= 0.0:
        return 0.0
    sigma = math.sqrt(sharpe_variance)
    a = _NORM.inv_cdf(1.0 - 1.0 / n_trials)
    b = _NORM.inv_cdf(1.0 - 1.0 / (n_trials * math.e))
    return sigma * ((1.0 - _EULER_MASCHERONI) * a + _EULER_MASCHERONI * b)


def deflated_sharpe_ratio(
    sr: float, n: int, skew: float, kurt: float, trial_sharpes: Sequence[float]
) -> float:
    """PSR against the multiple-testing-deflated benchmark E[max Sharpe] over the trials.

    ``trial_sharpes`` are every candidate gate's per-trade Sharpe (the trials selected over).
    With fewer than two trials the deflation benchmark is 0 and DSR collapses to PSR(0).
    """
    benchmark = expected_max_sharpe(_variance(trial_sharpes), len(trial_sharpes))
    return probabilistic_sharpe_ratio(sr, n, skew, kurt, benchmark=benchmark)


def min_track_record_length(
    sr: float, skew: float, kurt: float, *, benchmark: float = 0.0, confidence: float = 0.95
) -> float | None:
    """Minimum sample length ``n`` at which ``sr`` clears ``benchmark`` at ``confidence`` (AFML).

    The analytic inverse of :func:`probabilistic_sharpe_ratio`: solving ``PSR(sr, n) = confidence``
    for ``n`` gives ``n = 1 + (Φ⁻¹(confidence)·SE / (sr − benchmark))²`` with the same non-normal
    Sharpe standard-error factor. ``benchmark`` is the (optionally multiple-testing-deflated)
    Sharpe to beat — pass :func:`expected_max_sharpe` to deflate. Returns ``None`` when the target
    does not exceed the benchmark (``sr ≤ benchmark``) or the SE factor is degenerate — i.e. no
    finite sample can distinguish the edge.
    """
    if sr <= benchmark:
        return None
    se = _sharpe_se_factor(sr, skew, kurt)
    if se <= 0.0:
        return None
    z = _NORM.inv_cdf(confidence)
    return 1.0 + (z * se / (sr - benchmark)) ** 2


def sharpe_lower_bound(
    sr: float, n: int, skew: float, kurt: float, *, confidence: float = 0.95
) -> float:
    """One-sided ``confidence`` lower bound on the true per-trade Sharpe.

    ``sr - Φ⁻¹(confidence)·SE`` with the same non-normal SE as PSR. Raises ``ValueError``
    for ``n < 2``.
    """
    if n < 2:
        raise ValueError("n must be >= 2")
    se = _sharpe_se_factor(sr, skew, kurt) / math.sqrt(n - 1)
    return sr - _NORM.inv_cdf(confidence) * se


def _sharpe_se_factor(sr: float, skew: float, kurt: float) -> float:
    inner = 1.0 - skew * sr + ((kurt - 1.0) / 4.0) * sr * sr
    return math.sqrt(inner) if inner > 0.0 else 0.0


def _variance(values: Sequence[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    mean = fmean(values)
    return sum((v - mean) ** 2 for v in values) / (n - 1)
