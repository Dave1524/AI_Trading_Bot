"""Pure no-trade-zone veto for the HL risk gate (DoopieCash down-payment).

ONE responsibility: decide whether an entry sits in a vetoed band of the intrabar
range. No Redis, no agent state, no I/O — the agent owns orchestration; this
module owns only the band math.

DoopieCash's "5 levels" place longs BELOW the no-trade-zone (the range midpoint)
and shorts ABOVE it. The book draws that zone on the daily range; the live HL
feature set has no daily range, so we proxy the range with the 1m Bollinger band
and express price position as %B = (price - bb_lower) / (bb_upper - bb_lower).
A LONG in the upper part of the band (%B >= long_max) and a SHORT in the lower
part (%B <= short_min) are vetoed as "chasing the extreme"; everything between is
allowed. This is the interim proxy for the true daily-range 5-levels until a
session-range feature lands (North Star M1).

Fail-safe: never raises. A disabled gate, missing band fields, or a degenerate
band (bb_upper <= bb_lower, i.e. warmup) returns None (no veto) — consistent with
the codebase's "do not lock out on missing data" default (see strategy/regimes.py).
"""

from __future__ import annotations

from domain.types import Side


def no_trade_zone_reason(
    side: Side, price: float, features: dict, config: dict
) -> str | None:
    """Return a short veto reason, or None when the entry is allowed. Never raises.

    Vetoes a LONG whose %B >= ``no_trade_zone_long_max_pct_b`` (default 0.70) and a
    SHORT whose %B <= ``no_trade_zone_short_min_pct_b`` (default 0.30). Returns None
    when ``no_trade_zone_enabled`` is false or the band cannot be computed.
    """
    if not config.get("no_trade_zone_enabled", False):
        return None
    pct_b = _pct_b(price, features)
    if pct_b is None:
        return None
    long_max = float(config.get("no_trade_zone_long_max_pct_b", 0.70))
    short_min = float(config.get("no_trade_zone_short_min_pct_b", 0.30))
    if side == Side.LONG and pct_b >= long_max:
        return "no_trade_zone_long_extended"
    if side == Side.SHORT and pct_b <= short_min:
        return "no_trade_zone_short_extended"
    return None


def _pct_b(price: float, features: dict) -> float | None:
    """Position of ``price`` within the 1m Bollinger band, or None if uncomputable."""
    upper = features.get("bb_upper_1m")
    lower = features.get("bb_lower_1m")
    if upper is None or lower is None or price is None:
        return None
    span = float(upper) - float(lower)
    if span <= 0:
        return None
    return (float(price) - float(lower)) / span
