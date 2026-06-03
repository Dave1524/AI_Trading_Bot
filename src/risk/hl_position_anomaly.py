"""Pure position-size anomaly logic for the HL risk gate (Story 222).

ONE responsibility: statistics on a list of recent trade sizes. No Redis, no
agent state, no I/O — the agent owns orchestration and the rolling window; this
module owns only the math (rolling median + the 3x-median boundary test).

Fail-safe: neither function ever raises. They return conservative defaults
(median 0.0; not-anomalous) so a degenerate input can never produce a false
reject or a divide-by-zero in the caller's hot path.
"""

from __future__ import annotations

import statistics


def median_position_size(sizes: list[float]) -> float:
    """Return the median of `sizes`. Returns 0.0 for an empty list. Never raises."""
    if not sizes:
        return 0.0
    try:
        return float(statistics.median(sizes))
    except statistics.StatisticsError:
        return 0.0


def is_size_anomalous(
    proposed: float,
    sizes: list[float],
    multiplier: float,
    window: int,
) -> bool:
    """True iff len(sizes) >= window AND median(sizes) > 0 AND proposed > multiplier * median(sizes).

    Returns False when the window is not yet full (len(sizes) < window) — the
    absolute cap (HLRiskLimits.check_position_size) remains the guard in that
    regime. Returns False when median <= 0 (degenerate / warmup). Never raises.
    """
    if len(sizes) < window:
        return False
    median = median_position_size(sizes)
    if median <= 0.0:
        return False
    return proposed > multiplier * median
