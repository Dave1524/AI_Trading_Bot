"""StrategyMeta — a strategy's data-only declaration (North Star M1 §5).

The *declaration* third of the strategy contract: alongside what a strategy
CONSUMES (a feature snapshot) and PRODUCES (a Signal trade-intent), each strategy
DECLARES the context it is valid in. ``StrategyMeta`` is that declaration —

  - which **regimes / venues / symbols** the strategy may trade,
  - its authored **capital ceiling** ``capital_pct`` (a future allocator may
    lower this, never the strategy at runtime),
  - a **family / correlation tag** so the allocator knows two "different"
    strategies that are really one bet (§8),
  - the **management-profile key** (into the strategy config's
    ``management_profiles`` dict — see ``exits/management_profile.py``); the meta
    references the profile, it does not duplicate the stop-style / TP-split.

Pure data: frozen, hashable, JSON-serializable, no I/O. ``matches()`` is the
filter the registry / allocator uses to decide whether a strategy is eligible in
the current context.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from market_data.candles import KNOWN_BAR_INTERVALS

# Sentinel for "valid on every symbol" — distinct from an empty set (= no symbol).
ALL_SYMBOLS: object = object()

# Re-export so callers can import from strategy.meta without knowing about market_data.
__all__ = ["ALL_SYMBOLS", "KNOWN_BAR_INTERVALS", "StrategyMeta"]


@dataclass(frozen=True)
class StrategyMeta:
    """Static declaration of where/how a strategy is allowed to run.

    Fields:
        setup_id:                Stable strategy identifier (matches Signal.setup_id).
        display_name:            Human-readable name for dashboards / logs.
        family:                  Correlation tag (e.g. "trend"/"meanrev"/"breakout"/"apa").
        valid_regimes:           Regimes the strategy is eligible in (normalized to frozenset).
        capital_pct:             Authored capital ceiling in [0, 1]; allocator-overridable.
        management_profile_key:  Key into the strategy config's ``management_profiles`` dict.
        venues:                  Venues the strategy supports (default {"hyperliquid"}).
        symbols:                 Allowed symbols, or ``ALL_SYMBOLS`` for any (the default).
    """

    setup_id: str
    display_name: str
    family: str
    valid_regimes: frozenset[str]
    capital_pct: float
    management_profile_key: str
    venues: frozenset[str] = field(default_factory=lambda: frozenset({"hyperliquid"}))
    symbols: object = ALL_SYMBOLS
    bar_interval: str = "1m"

    def __post_init__(self) -> None:
        # Normalize iterables to frozensets so equality/hashing are order-independent
        # and callers may pass tuples/lists. ALL_SYMBOLS passes through untouched.
        object.__setattr__(self, "valid_regimes", frozenset(self.valid_regimes))
        object.__setattr__(self, "venues", frozenset(self.venues))
        if self.symbols is not ALL_SYMBOLS:
            object.__setattr__(self, "symbols", frozenset(self.symbols))  # type: ignore[arg-type]
        if str(self.bar_interval) not in KNOWN_BAR_INTERVALS:
            raise ValueError(
                f"bar_interval {self.bar_interval!r} not in {sorted(KNOWN_BAR_INTERVALS)}"
            )

    def matches(
        self, *, regime: str | None, venue: str, symbol: str
    ) -> bool:
        """Return True when this strategy is eligible in the given context.

        Guard clauses, all conjunctive:
          - venue must be in ``venues``;
          - symbol must be in ``symbols`` (or ``symbols is ALL_SYMBOLS``);
          - regime must be in ``valid_regimes`` — UNLESS ``regime is None``,
            in which case the regime dimension is not filtered (a caller that
            does not yet know the regime still gets venue/symbol filtering).
        """
        if venue not in self.venues:
            return False
        if self.symbols is not ALL_SYMBOLS and symbol not in self.symbols:  # type: ignore[operator]
            return False
        if regime is not None and regime not in self.valid_regimes:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        """JSON-serializable view. Frozensets become sorted lists; ``ALL_SYMBOLS`` → None."""
        return {
            "setup_id": self.setup_id,
            "display_name": self.display_name,
            "family": self.family,
            "valid_regimes": sorted(self.valid_regimes),
            "capital_pct": self.capital_pct,
            "management_profile_key": self.management_profile_key,
            "venues": sorted(self.venues),
            "symbols": None if self.symbols is ALL_SYMBOLS else sorted(self.symbols),  # type: ignore[arg-type]
            "bar_interval": self.bar_interval,
        }
