"""Structural range-based no-trade-zone veto for the HL risk gate.

ONE responsibility: decide whether an entry sits in a vetoed band of the
structural range. No Redis, no agent state, no I/O — the agent owns
orchestration; this module owns only the band math.

Source: DoopieCash "5 levels" doctrine (snag #50).
  - Level 3 (midpoint) = no-trade zone: when price is within the middle portion
    of the structural daily range, all entries (LONG and SHORT) are suppressed —
    "beter geen trade dan een slechte trade" (better no trade than a bad one).
  - Additionally, a LONG chasing the top of the range (range_pct >= long_max) or
    a SHORT chasing the bottom (range_pct <= short_min) is vetoed as "extended".

The ``range_pct`` feature key is written by ``OnlineFeatureEngine`` (North Star M1
structural range layer). It equals ``(price − range_low) / (range_high − range_low)``
at the most recent 1m close; ``None`` during warmup (< min_bars) or when the span
is degenerate. See ``src/features/range_levels.py`` and the brief
``hl-structural-range-volume-features.md``.

Previous interim proxy: Bollinger %B (``bb_upper_1m`` / ``bb_lower_1m``) — retired
once the structural range feature landed. The %B helper no longer drives this veto.

Fail-safe: never raises. A disabled gate, missing ``range_pct`` (warmup), or
degenerate feature values returns None (no veto) — consistent with the codebase's
"do not lock out on missing data" default (see strategy/regimes.py).
"""

from __future__ import annotations

from domain.types import Side


def no_trade_zone_reason(
    side: Side, price: float, features: dict, config: dict, bar_interval: str = "1m"
) -> str | None:
    """Return a short veto reason, or None when the entry is allowed. Never raises.

    Veto priority (checked in order):
      1. Mid-range (side-agnostic, DoopieCash Level 3):
         ``no_trade_zone_mid_low <= range_pct <= no_trade_zone_mid_high``
         → returns ``"no_trade_zone_mid_range"``.
      2. LONG at top of range:
         ``range_pct >= no_trade_zone_long_max``
         → returns ``"no_trade_zone_long_extended"``.
      3. SHORT at bottom of range:
         ``range_pct <= no_trade_zone_short_min``
         → returns ``"no_trade_zone_short_extended"``.

    Interval scope (B8b): ``range_pct`` is a 1m-scale structural feature (computed
    at the most recent 1m close). Applying this veto to a signal on a coarser
    interval vetoes a daily-extreme fade for sitting mid-range on the *minutes*
    scale — a category error. So the veto only applies when ``bar_interval == "1m"``;
    any other interval returns None (exempt). Defaults to "1m" so 1m callers and
    all pre-B8b call sites are byte-identical.

    Returns None when ``bar_interval`` is not "1m", ``no_trade_zone_enabled`` is
    false, or ``range_pct`` is absent / None (e.g. feature engine still warming up).

    Config keys (all optional, with defaults):
      ``no_trade_zone_enabled``    bool   default False (opt-in)
      ``no_trade_zone_mid_low``    float  default 0.40
      ``no_trade_zone_mid_high``   float  default 0.60
      ``no_trade_zone_long_max``   float  default 0.70
      ``no_trade_zone_short_min``  float  default 0.30
    """
    if bar_interval != "1m":
        return None

    if not config.get("no_trade_zone_enabled", False):
        return None

    range_pct = _range_pct(features)
    if range_pct is None:
        return None

    # Mid-range no-trade zone (side-agnostic) — DoopieCash Level 3.
    mid_low = float(config.get("no_trade_zone_mid_low", 0.40))
    mid_high = float(config.get("no_trade_zone_mid_high", 0.60))
    if mid_low <= range_pct <= mid_high:
        return "no_trade_zone_mid_range"

    # Directional extreme vetoes.
    long_max = float(config.get("no_trade_zone_long_max", 0.70))
    short_min = float(config.get("no_trade_zone_short_min", 0.30))
    if side == Side.LONG and range_pct >= long_max:
        return "no_trade_zone_long_extended"
    if side == Side.SHORT and range_pct <= short_min:
        return "no_trade_zone_short_extended"

    return None


def _range_pct(features: dict) -> float | None:
    """Return the structural range_pct from features, or None if absent/None."""
    val = features.get("range_pct")
    if val is None:
        return None
    return float(val)
