"""Dynamic signal-confidence model (HL trade analysis 2026-06-15 REC 3).

Replaces the fixed-confidence stubs (trend_continuation=0.65, v_reversal=0.62) that
made the TA agent's confidence gate (``min_confidence_threshold``, 0.58) pure theater
and broke its arbitration. With every setup pinned at a constant, every signal cleared
the 0.58 gate AND ``trend_continuation`` (0.65) out-ranked ``v_reversal`` (0.62) — so
the structure-blind trend setup won every contested bar and fired into chop.

A strategy maps each passed condition's strength ABOVE its own threshold to a [0, 1]
component, then blends the components into a confidence in ``[floor, ceiling]``:
  - a marginal entry (every leg barely above threshold) lands near ``floor`` — set
    below the gate so chop is suppressed before it ever sizes;
  - a strong entry approaches ``ceiling``;
  - a structural setup (V-Reversal) uses a higher ``floor`` so a confirmed pattern
    out-ranks a marginal trend, promoting M1 through the existing arbitration with no
    new selection machinery.

Pure: no I/O, no Redis, no config reads. Callers pass values + bounds.
"""

from __future__ import annotations

from collections.abc import Iterable


def _clamp01(x: float) -> float:
    if x < 0.0:
        return 0.0
    return 1.0 if x > 1.0 else x


def excess_strength(value: float, threshold: float, *, span: float) -> float:
    """Normalized strength of ``value`` above ``threshold``: 0.0 at the threshold,
    ramping linearly to 1.0 a full ``span`` beyond it (saturating). At or below the
    threshold → 0.0; a non-positive ``span`` → 0.0 (degenerate, no information).

    Example: ``excess_strength(adx, 25, span=25)`` maps ADX 25→0, 37.5→0.5, 50→1.0.
    """
    if span <= 0:
        return 0.0
    return _clamp01((value - threshold) / span)


def blend_confidence(
    components: Iterable[float], *, floor: float, ceiling: float
) -> float:
    """Map [0, 1] strength components to a confidence in ``[floor, ceiling]``.

    The mean component strength positions the result in the band: all-zero (every
    leg sitting at its threshold) → ``floor``; all-one → ``ceiling``. An empty
    sequence → ``floor``. ``ceiling`` is clamped to >= ``floor`` so a misconfigured
    band can never invert the ranking.
    """
    ceiling = max(ceiling, floor)
    items = [_clamp01(c) for c in components]
    if not items:
        return floor
    strength = sum(items) / len(items)
    return floor + (ceiling - floor) * strength
