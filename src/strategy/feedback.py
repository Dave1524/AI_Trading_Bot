"""Pure feedback-threshold helper for the Risk → TA A2A loop (Story 213 / AGT-03).

This module owns the *arithmetic* of the confidence-threshold nudge so that
neither agent embeds the bounds logic. It has no Redis dependency and no I/O —
stdlib only — and is therefore trivially unit-testable.

Contract:
  - `compute_feedback_threshold(base, delta, cap)` raises `base` by a single
    `delta`, hard-bounded so the result never exceeds `base + cap`.
  - `FEEDBACK_TTL_SEC` / `FEEDBACK_WINDOW_SEC` are fixed per the story's
    acceptance criteria (TTL 300s on the feedback hash; 60s "recent rejection"
    window). They live here, not in config, because the AC fixes them.
"""

from __future__ import annotations

FEEDBACK_TTL_SEC: int = 300  # feedback hash TTL (matches acceptance criteria)
FEEDBACK_WINDOW_SEC: int = 60  # "recent rejection" window (matches acceptance criteria)


def compute_feedback_threshold(base: float, delta: float, cap: float) -> float:
    """Return the raised confidence threshold after a single feedback nudge.

    The threshold is raised by exactly one ``delta`` and hard-bounded so it can
    never exceed ``base + cap``::

        raised = min(base + delta, base + cap)

    Args:
        base:  Baseline confidence threshold (``config.risk.min_confidence_threshold``).
        delta: Per-rejection nudge (``config.risk.risk_feedback_threshold_delta``).
        cap:   Maximum total raise above ``base``
               (``config.risk.risk_feedback_threshold_cap``).

    Returns:
        A float in ``[base, base + cap]`` (assuming a non-negative ``delta``).
        Total contract: always returns a float; never raises.
    """
    return min(base + delta, base + cap)
