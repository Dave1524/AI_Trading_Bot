"""A replay's real bar cadence, measured from its own event stream (HL PR-28).

The declared ``bar_interval`` is a LABEL the caller typed; this is the FACT the
data exhibits. They are routinely different — every OHLC source stamps uniform
60_000 ms timestamps regardless of ``--interval``, and ``ArchiveDataSource``
takes no interval parameter at all and always replays its recorded ~1 m cadence.
Arithmetic that divides by the label rather than the fact produced a 1440x
funding over-accrual (Snag #57); this module is the single owner of the fact so
no consumer has to choose again.

Two distinct readings, deliberately not collapsed into one:

``last_gap_ms`` is THIS bar's real elapsed time — what per-bar pro-ration (funding)
must use, because a stream with a session gap genuinely skipped that time.

``representative_ms`` is the run-level cadence for the manifest, taken as the
MEDIAN gap. The median is what makes a partial archive day usable: a handful of
recording gaps cannot drag it, where a mean would land between two cadences and
describe neither. It is a summary for downstream readers (``mean_bars_held``),
never an input to per-bar accrual.

This module deliberately says nothing about WALL-CLOCK truth. bt-row timestamps
remain synthetic (a "1d" OHLC replay still advances 60 s per bar) — that is the
separate, known-open trap #1b. Spacing is derived here; calendar time is not.
"""

from __future__ import annotations

from statistics import median

__all__ = ["ObservedBarSpacing"]


class ObservedBarSpacing:
    """Accumulates inter-bar gaps and reports the stream's cadence."""

    def __init__(self) -> None:
        self._previous_ts: int | None = None
        self._gaps: list[int] = []
        self._last_gap_ms: int | None = None

    def observe(self, exchange_ts: int) -> int | None:
        """Record one bar's timestamp; return the gap since the previous bar.

        Returns ``None`` for the first bar (no elapsed time to measure yet) and
        for any non-positive gap — a duplicate or backward timestamp is a clock
        artifact, and the failure-safe reading of "no time passed" is zero
        accrual rather than a negative one.
        """
        previous = self._previous_ts
        self._previous_ts = exchange_ts
        if previous is None:
            self._last_gap_ms = None
            return None
        gap = exchange_ts - previous
        if gap <= 0:
            self._last_gap_ms = None
            return None
        self._gaps.append(gap)
        self._last_gap_ms = gap
        return gap

    @property
    def last_gap_ms(self) -> int | None:
        """The most recently observed gap, or ``None`` if there isn't one yet."""
        return self._last_gap_ms

    @property
    def representative_ms(self) -> int | None:
        """The run's median inter-bar gap; ``None`` before two bars have arrived."""
        if not self._gaps:
            return None
        return int(median(self._gaps))
