"""Strategy-family taxonomy for the M3 allocator.

The family tag is what lets the portfolio-risk layer (m3-2) stop correlated
strategies from concentrating: trend_continuation and breakout are the same
directional momentum bet in a trend — two longs on BTC from different setups
are not independent risk. The family tag captures this.

This taxonomy is config-declared (not derived from live strategy code) to decouple
M3 from the unmerged North Star M1 strategy registry — see README §4.5.
"""

from __future__ import annotations

# Default family mapping for the live HL setups.
# trend_continuation and breakout share the "momentum" family because both fire
# in the same direction during a trend — they are NOT independent bets.
# v_reversal (DoopieCash APA snap-back, North Star M1) is a counter-trend reversal,
# uncorrelated with the momentum bucket, so it gets its own "apa" family — capped
# independently by allocator_max_family_heat_R.
DEFAULT_FAMILIES: dict[str, str] = {
    "hl_trend_continuation": "momentum",
    "hl_breakout": "momentum",
    "hl_mean_reversion": "reversion",
    "hl_range_reversion": "reversion",
    "hl_v_reversal": "apa",
    "hl_abrupte_ontsnapping": "apa",
    "hl_onderbreking": "apa",
    # EWMAC (B1) is a directional trend bet — its own "trend" family, distinct from
    # the "momentum" breakout/trend_continuation bucket and the counter-trend "apa"
    # bucket, so its open R is capped independently by allocator_max_family_heat_R.
    "hl_ewmac": "trend",
    # Funding Carry (B2) is a near-orthogonal carry bet — its own "carry" family so
    # its open R is capped independently by allocator_max_family_heat_R.
    "hl_funding_carry": "carry",
}


def resolve_families(
    setup_ids: list[str] | set[str],
    overrides: dict[str, str],
) -> dict[str, str]:
    """Resolve the family for each setup_id by merging defaults with caller overrides.

    Priority: overrides > DEFAULT_FAMILIES > "unknown".

    Parameters
    ----------
    setup_ids:
        The setup IDs to classify (e.g. the active set for this tick).
    overrides:
        Caller-supplied overrides — from the ``allocator_family_overrides`` config
        knob. Takes precedence over DEFAULT_FAMILIES.

    Returns
    -------
    dict[str, str]
        Mapping of setup_id → family for every ID in setup_ids.
        Unknown setup IDs not covered by defaults or overrides map to "unknown".
    """
    result: dict[str, str] = {}
    for sid in setup_ids:
        if sid in overrides:
            result[sid] = overrides[sid]
        elif sid in DEFAULT_FAMILIES:
            result[sid] = DEFAULT_FAMILIES[sid]
        else:
            result[sid] = "unknown"
    return result
