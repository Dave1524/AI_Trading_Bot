"""The ONE owner of the time-stop horizon: bars of the strategy's clock (Snag #67).

A time stop is ``N bars of the strategy's own bar_interval`` — never a flat
wall-clock number. Before this module the concept lived at five sites in two
units (seconds at the planner/executor/walk-forward, bars in the harness) and
the harness hardcoded ``0`` while live enforced a 1h clock, so every backtest
compared a clockless exit engine against a clocked one. All sites now resolve
their bar count here and convert here; no second arithmetic exists anywhere.

The legacy wall-clock keys refuse loudly instead of mapping silently: a silent
``time_stop_sec -> bars`` conversion is how flat-seconds behavior would survive
the rename. ``shadow_time_stop_sec`` is exempt by name — it is a frozen
historical control (see ``exits/shadow_exit.py``), not a live horizon.
"""

from __future__ import annotations

from collections.abc import Mapping

from market_data.candles import bar_interval_seconds

# Refused wherever a time-stop config is resolved. Deliberately NOT including
# shadow_time_stop_sec (frozen A/B control, wall-clock by design).
LEGACY_TIME_STOP_KEYS: tuple[str, ...] = ("time_stop_sec", "time_stop_sec_range")


def reject_legacy_time_stop_keys(config: Mapping, context: str = "config") -> None:
    """Raise ``ValueError`` when a config still carries a wall-clock time stop."""
    present = [key for key in LEGACY_TIME_STOP_KEYS if key in config]
    if present:
        raise ValueError(
            f"{context} carries legacy wall-clock time-stop key(s) {present}; "
            "the time stop is expressed in bars of the strategy's clock — "
            "use time_stop_bars (0 = disabled)"
        )


def resolve_time_stop_bars(config: Mapping, context: str = "config") -> int:
    """The configured horizon in bars; ``0`` = disabled. Refuses legacy keys."""
    reject_legacy_time_stop_keys(config, context)
    return int(config.get("time_stop_bars", 0) or 0)


def horizon_seconds(time_stop_bars: int, bar_interval: str) -> float:
    """Wall-clock span of ``time_stop_bars`` bars of ``bar_interval``; 0.0 = disabled.

    Raises ``ValueError`` on an unknown interval — callers hold intervals that
    were validated against ``KNOWN_BAR_INTERVALS`` at the boundary, so reaching
    the error means a corrupted position record, not a config choice.
    """
    if time_stop_bars <= 0:
        return 0.0
    return time_stop_bars * bar_interval_seconds(bar_interval)
