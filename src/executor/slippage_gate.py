"""Slippage gate — wraps `slippage_reject` with a structured rejection payload."""

from __future__ import annotations

from executor.slippage_check import slippage_reject

SLIPPAGE_REJECT_REASON = "slippage_reject"


def check_slippage(
    slippage_pct: float,
    max_slippage_pct: float,
) -> tuple[str, dict[str, float]] | None:
    """Return None on pass, else a `(reason, extra)` tuple for `_record_decision_event`.

    `extra` mirrors the field names the dashboard already reads from `executor:decisions`.
    """
    if not slippage_reject(slippage_pct, max_slippage_pct):
        return None
    return SLIPPAGE_REJECT_REASON, {
        "estimated_slippage_pct": slippage_pct,
        "max_slippage_pct": max_slippage_pct,
    }
