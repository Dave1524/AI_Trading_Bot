"""SPEC-003: Time-based exposure — max 10% capital at risk; exposure decay.

MVP: Simple linear decay — exposure at t = exposure_at_place * (1 - elapsed / time_horizon)
for open trades; aggregate <= max_exposure_pct. Documented in code; defer refinement to UAT.
"""

from dataclasses import dataclass


@dataclass
class OpenPosition:
    """Representation of an open position for exposure calculation."""

    size_pct: float
    timestamp_placed: float
    time_horizon_sec: int


def decayed_exposure(pos: OpenPosition, now_ts: float) -> float:
    """Linear decay: exposure = size_pct * (1 - elapsed / time_horizon)."""
    elapsed = now_ts - pos.timestamp_placed
    if elapsed >= pos.time_horizon_sec or pos.time_horizon_sec <= 0:
        return 0.0
    decay = 1.0 - (elapsed / pos.time_horizon_sec)
    return pos.size_pct * decay


def total_exposure_pct(
    open_positions: list[OpenPosition],
    now_ts: float,
) -> float:
    """Aggregate decayed exposure across all open positions."""
    return sum(decayed_exposure(p, now_ts) for p in open_positions)


def exposure_exceeded(
    open_positions: list[OpenPosition],
    proposed_size_pct: float,
    now_ts: float,
    max_exposure_pct: float,
) -> bool:
    """True if adding proposed_size_pct would exceed max exposure."""
    current = total_exposure_pct(open_positions, now_ts)
    return (current + proposed_size_pct) > max_exposure_pct
