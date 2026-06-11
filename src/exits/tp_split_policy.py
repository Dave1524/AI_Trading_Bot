"""TPSplitPolicy — named multi-tranche take-profit split schemes (North Star M0.4).

DoopieCash-derived presets (Docs/Reference/DoopieCash-Method.md §4.2): an ordered
tuple of tranche fractions of the INITIAL position size. When ``runner_last`` is
True the final tranche is the runner ("loper") — it receives no TP price and is
exempt from the priced ladder, riding the stop/trail instead (M0.2). "Always
leave TP1": a runner policy must keep at least one priced tranche.

Pure domain — no Redis, no agents, no config imports. The constructor raises on
invalid fractions (a config-file error must be loud); ``tp_split_policy_from``
is the fail-safe parser for wire/config values and returns None (= legacy
single-TP behavior) instead of raising into a trading path.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_SUM_TOLERANCE = 1e-6


@dataclass(frozen=True)
class TPSplitPolicy:
    """An ordered scale-out scheme: fractions of the initial size, summing to 1.0."""

    name: str
    splits: tuple[float, ...]
    runner_last: bool = True

    def __post_init__(self) -> None:
        _validate_splits(self.splits, self.runner_last)

    @property
    def priced_fractions(self) -> tuple[float, ...]:
        """Fractions that get a TP price on the ladder (runner excluded)."""
        return self.splits[:-1] if self.runner_last else self.splits

    @property
    def runner_fraction(self) -> float:
        """Fraction left riding past the last priced TP; 0.0 when fully priced."""
        return self.splits[-1] if self.runner_last else 0.0

    @property
    def n_priced(self) -> int:
        return len(self.priced_fractions)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "splits": list(self.splits),
            "runner_last": self.runner_last,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> TPSplitPolicy:
        return cls(
            name=str(d["name"]),
            splits=tuple(float(s) for s in d["splits"]),
            runner_last=bool(d.get("runner_last", True)),
        )


def _validate_splits(splits: tuple[float, ...], runner_last: bool) -> None:
    if not splits:
        raise ValueError("TPSplitPolicy needs at least one tranche")
    if any(s <= 0 for s in splits):
        raise ValueError(f"every tranche fraction must be > 0, got {splits}")
    if abs(sum(splits) - 1.0) > _SUM_TOLERANCE:
        raise ValueError(f"tranche fractions must sum to 100%, got {sum(splits):.6f}")
    if runner_last and len(splits) < 2:
        raise ValueError("a runner policy must keep at least one priced TP (always leave TP1)")


PRESET_40_40_20 = TPSplitPolicy(name="40_40_20", splits=(0.40, 0.40, 0.20))
PRESET_30_30_40 = TPSplitPolicy(name="30_30_40", splits=(0.30, 0.30, 0.40))
PRESET_5X20 = TPSplitPolicy(name="5x20", splits=(0.20, 0.20, 0.20, 0.20, 0.20))

TP_SPLIT_PRESETS: dict[str, TPSplitPolicy] = {
    policy.name: policy for policy in (PRESET_40_40_20, PRESET_30_30_40, PRESET_5X20)
}


def tp_split_policy_from(value: object) -> TPSplitPolicy | None:
    """Resolve a config/wire value to a policy; None means legacy single-TP.

    Accepts a preset name (case/whitespace tolerant), a ``to_dict`` payload, or
    an existing policy. Fail-safe: anything unknown or malformed returns None.
    """
    if isinstance(value, TPSplitPolicy):
        return value
    if isinstance(value, str):
        return TP_SPLIT_PRESETS.get(value.strip().lower())
    if isinstance(value, dict):
        try:
            return TPSplitPolicy.from_dict(value)
        except (KeyError, TypeError, ValueError):
            return None
    return None
