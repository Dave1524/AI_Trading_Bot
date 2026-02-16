"""SPEC-002 / AC-03: Contrarian logic — Polymarket odds as features.

When TA probability diverges from market odds by more than threshold, apply contrarian
adjustment (fade the crowd): adjust probability and confidence for audit.
"""

from __future__ import annotations


def apply_contrarian_logic(
    ta_probability: float,
    market_odds: float,
    divergence_threshold_pct: float,
    contrarian_enabled: bool,
) -> tuple[float, float, bool]:
    """Compare TA probability vs market odds; apply contrarian adjustment if divergence > threshold.

    Args:
        ta_probability: TA-derived win probability [0, 1].
        market_odds: Market implied probability (e.g. mid or yes_price) [0, 1].
        divergence_threshold_pct: Threshold as fraction (e.g. 0.05 = 5%).
        contrarian_enabled: If False, returns (ta_probability, 0.0, False).

    Returns:
        (adjusted_probability, confidence_adjustment, contrarian_divergence).
        - adjusted_probability: May lean against crowd when divergence and enabled.
        - confidence_adjustment: Added to base confidence when TA and contrarian align; subtracted when conflict.
        - contrarian_divergence: True when divergence > threshold (for tagging).
    """
    if not contrarian_enabled:
        return (ta_probability, 0.0, False)

    divergence = abs(ta_probability - market_odds)
    if divergence <= divergence_threshold_pct:
        return (ta_probability, 0.0, False)

    # Contrarian: lean against market (fade the crowd)
    # If TA says 0.6 and market says 0.4, we're aligned (both bullish) -> increase confidence
    # If TA says 0.6 and market says 0.9, we conflict (TA less bullish) -> decrease confidence
    same_side = (ta_probability > 0.5) == (market_odds > 0.5)
    if same_side:
        confidence_adjustment = 0.05  # TA and contrarian align
        # Slight pull toward TA (we trust our signal when aligned)
        adjusted_probability = ta_probability
    else:
        confidence_adjustment = -0.05  # Conflict: reduce confidence
        # Blend slightly toward market (fade our extreme)
        adjusted_probability = 0.5 * ta_probability + 0.5 * market_odds

    return (
        max(0.0, min(1.0, adjusted_probability)),
        confidence_adjustment,
        True,
    )
