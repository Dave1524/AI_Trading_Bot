"""SPEC-003: Position sizing — Kelly + edge; caps at 0.5% capital and 1% liquidity."""


def kelly_fraction(probability: float, odds_payout: float = 0.9) -> float:
    """Kelly criterion: f = (b*p - q) / b where b = payout, p = prob, q = 1-p.

    For binary (Polymarket): payout ~ 0.9 per unit. Returns fraction of capital (0-1).
    """
    if probability <= 0 or probability >= 1:
        return 0.0
    q = 1.0 - probability
    b = odds_payout
    f = (b * probability - q) / b
    return max(0.0, min(1.0, f))


def cap_position_pct(
    proposed_size_pct: float,
    capital_usd: float,
    available_liquidity_usd: float,
    max_position_pct_hard_cap: float = 0.005,
    max_position_pct_of_liquidity: float = 0.01,
) -> tuple[float, str]:
    """Cap proposed position size to 0.5% capital and 1% liquidity.

    Returns (capped_size_pct, reason). If proposed exceeds caps, returns
    the minimum cap and reason=size_cap. Otherwise returns proposed and reason=ok.
    """
    cap_capital = max_position_pct_hard_cap
    cap_liq_pct = available_liquidity_usd * max_position_pct_of_liquidity / capital_usd if capital_usd > 0 else 0.0

    effective_cap_pct = min(cap_capital, cap_liq_pct) if cap_liq_pct > 0 else cap_capital

    if proposed_size_pct > effective_cap_pct:
        return effective_cap_pct, "size_cap"
    return proposed_size_pct, "ok"
