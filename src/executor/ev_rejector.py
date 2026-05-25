"""EV-after-costs gate — wraps `passes_consumption_rule` with a structured rejection payload."""

from __future__ import annotations

from executor.consumption_rule import passes_consumption_rule

EV_REJECT_REASON = "ev_below_buffer"


def check_ev_after_costs(
    ev_after_costs_bps: float,
    min_buffer_bps: float,
) -> tuple[str, dict[str, float]] | None:
    """Return None on pass, else a `(reason, extra)` tuple for `_record_decision_event`.

    `extra` carries both input values verbatim so dashboards can surface the gap.
    """
    if passes_consumption_rule(ev_after_costs_bps, min_buffer_bps):
        return None
    return EV_REJECT_REASON, {
        "ev_after_costs_bps": ev_after_costs_bps,
        "min_edge_buffer_bps": min_buffer_bps,
    }
