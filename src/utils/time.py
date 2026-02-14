"""Time utilities for PolyScalper AI."""

import time


def now_timestamp() -> float:
    """Return current time as epoch float (seconds)."""
    return time.time()


def elapsed_ms(start: float) -> float:
    """Return elapsed milliseconds since `start` (epoch float)."""
    return (time.time() - start) * 1000.0


def sleep_until_next_cycle(cycle_interval_sec: float, cycle_start: float) -> None:
    """Sleep until the next cycle boundary.

    If the cycle already exceeded the interval, returns immediately.
    """
    elapsed = time.time() - cycle_start
    remaining = cycle_interval_sec - elapsed
    if remaining > 0:
        time.sleep(remaining)
