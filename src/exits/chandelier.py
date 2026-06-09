"""Pure Chandelier trailing-stop calculator (SPEC-009 S3.3, S5).

A Chandelier stop hangs a fixed ATR multiple below the highest high reached
since entry (LONG), or above the lowest low (SHORT). It RATCHETS — it only ever
moves in the trade's favour and never widens. Citing Elder (1993) *Trading for a
Living*: ``HighestHigh(22) - 3*ATR``.

NO Redis, NO ``contracts`` imports. This story ships the pure function only;
active management (driving live stop orders off it) is Story 06.
"""

from __future__ import annotations

_SIDE_LONG = "LONG"


def chandelier_level(highest_high: float, atr: float, k: float = 3.0, side: str = "LONG") -> float:
    """Stateless single-bar Chandelier level.

    LONG: ``highest_high - k*ATR`` (hangs below the swing high).
    SHORT: ``highest_high + k*ATR`` (hangs above the swing low; pass the lowest
    low as ``highest_high``).
    """
    distance = k * atr
    if side.upper() == _SIDE_LONG:
        return highest_high - distance
    return highest_high + distance


class ChandelierTrail:
    """Stateful Chandelier exit tracker over a rolling ``period``-bar window.

    Returns ``None`` until ``period`` bars have been seen (warmup), then the
    ratcheted level. LONG tracks the highest high and only raises the stop;
    SHORT tracks the lowest low and only lowers it. Returns ``None`` (no raise)
    when ATR is missing for a bar (failure-safe).
    """

    def __init__(self, period: int = 22, k: float = 3.0, side: str = "LONG") -> None:
        self._period = max(int(period), 1)
        self._k = float(k)
        self._long = side.upper() == _SIDE_LONG
        self.reset()

    def reset(self) -> None:
        """Clear the rolling window and the ratcheted level (restarts warmup)."""
        self._window: list[float] = []
        self._level: float | None = None

    def update(self, high: float, atr: float | None) -> float | None:
        """Feed one bar's high (LONG) or low (SHORT) + ATR; return the level."""
        if atr is None:
            return None
        self._push(high)
        if len(self._window) < self._period:
            return None
        return self._ratchet(self._extreme(), atr)

    def _push(self, value: float) -> None:
        self._window.append(value)
        if len(self._window) > self._period:
            self._window.pop(0)

    def _extreme(self) -> float:
        return max(self._window) if self._long else min(self._window)

    def _ratchet(self, extreme: float, atr: float) -> float:
        candidate = chandelier_level(
            extreme, atr, k=self._k, side=_SIDE_LONG if self._long else "SHORT"
        )
        self._level = self._tighten(candidate)
        return self._level

    def _tighten(self, candidate: float) -> float:
        if self._level is None:
            return candidate
        return max(self._level, candidate) if self._long else min(self._level, candidate)
