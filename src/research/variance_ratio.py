"""Lo-MacKinlay variance ratio — research-only HTF trend/range statistic (RESEARCH-001 §9).

Research-only: never imported by the live bot/engine. The regime-gate screen's non-ADX
candidate gate (the brief's "Variance-Ratio variant"). ``VR(q)`` contrasts the variance of
``q``-period log-returns against ``q ×`` the 1-period variance:

  - ``VR(q) > 1`` ⇒ positive serial correlation — moves persist (a *trend*).
  - ``VR(q) < 1`` ⇒ negative serial correlation — moves revert (a *range*).
  - ``VR(q) ≈ 1`` ⇒ a random walk (no exploitable structure).

Pure and stdlib-only (``math``), matching ``research.cpcv``'s no-dependency posture. Uses the
overlapping, bias-corrected estimator (Lo & MacKinlay 1988) so each lag reuses the full sample.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

__all__ = ["VR_NEUTRAL", "VR_RANGE", "VR_TREND", "variance_ratio", "vr_regime"]

VR_TREND = "TREND"
VR_RANGE = "RANGE"
VR_NEUTRAL = "NEUTRAL"


def variance_ratio(prices: Sequence[float], q: int) -> float | None:
    """Overlapping, bias-corrected Lo-MacKinlay variance ratio of log-prices at lag ``q``.

    ``prices`` are ascending closes. Returns ``None`` when the sample is too short
    (need more than ``q + 1`` prices), any price is non-positive, or the 1-period
    variance is degenerate. Raises ``ValueError`` for ``q < 2``.
    """
    if q < 2:
        raise ValueError("q must be >= 2")
    n = len(prices) - 1  # number of 1-period returns
    if n <= q or any(p <= 0 for p in prices):
        return None

    x = [math.log(p) for p in prices]
    mu = (x[-1] - x[0]) / n

    var_1 = sum((x[t] - x[t - 1] - mu) ** 2 for t in range(1, len(x))) / (n - 1)
    if var_1 <= 0.0:
        return None

    # m already carries the factor q, so var_q is per-period and comparable to var_1
    # (Lo-MacKinlay 1988): VR = var_q / var_1, ≈ 1 under a random walk.
    m = q * (n - q + 1) * (1.0 - q / n)
    if m <= 0.0:
        return None
    var_q = sum((x[t] - x[t - q] - q * mu) ** 2 for t in range(q, len(x))) / m

    return var_q / var_1


def vr_regime(vr: float | None, *, band: float = 0.10) -> str:
    """Map a variance ratio to a regime label with a neutral dead-band around 1.0.

    ``vr > 1 + band`` → TREND, ``vr < 1 - band`` → RANGE, otherwise NEUTRAL. A ``None``
    (warmup / degenerate) variance ratio is NEUTRAL — the safe no-trade default.
    """
    if vr is None:
        return VR_NEUTRAL
    if vr > 1.0 + band:
        return VR_TREND
    if vr < 1.0 - band:
        return VR_RANGE
    return VR_NEUTRAL
