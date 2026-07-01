"""Manual-ratchet rung selection + runner-phase logic (North Star M0.3/REC 2).

Extracted from the live executor (``_maybe_ratchet_stop``/``_is_runner_phase``
in ``agents/hl_executor_agent.py``) so the backtest can replay the IDENTICAL
stop-management decisions over archived data — the tranche-fill mechanics
differ (per-tick vs per-bar), but which rung the stop ratchets to, and when a
ladder has exhausted into a trailing runner, must be the SAME calculation
everywhere (single source of truth, no duplicated "same thing").

No Redis, no domain-event imports beyond ``Side`` — same purity bar as
``exits/stop_engine.py``.
"""

from __future__ import annotations

from collections.abc import Sequence

from domain.types import Side


def next_ratchet_stop_px(
    entry_px: float,
    tp_targets_px: Sequence[float],
    tranches_filled: int,
    side: Side,
) -> float | None:
    """The M0.3 manual-ratchet stop rung for the given tranche-fill count.

    TP1 fill (``tranches_filled == 1``) ratchets the stop to EXACTLY
    ``entry_px`` (no ATR buffer — that belongs to the MFE-breakeven path, which
    the ratchet style disables). TPk fill (``tranches_filled == k >= 2``)
    ratchets to TP(k-1), i.e. ``tp_targets_px[tranches_filled - 2]``.

    Returns None before the first tranche has filled — the caller decides
    whether a ratchet applies at all (the live ``stop_style``/backtest
    ``exit_style`` gate stays there) and owns the tighten-only comparison
    against the current stop (never loosens it).
    """
    if tranches_filled < 1:
        return None
    if tranches_filled == 1:
        return entry_px
    return tp_targets_px[tranches_filled - 2]


def is_runner_phase(
    tp_targets_px: Sequence[float],
    tranches_filled: int,
    size: float,
    dust_threshold: float,
) -> bool:
    """True once a priced ladder's rungs are all filled and a runner fraction
    (size strictly above ``dust_threshold``) is still open."""
    if not tp_targets_px or tranches_filled < len(tp_targets_px):
        return False
    return size > dust_threshold
