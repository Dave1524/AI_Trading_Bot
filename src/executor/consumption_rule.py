"""Executor consumption rule: ev_after_costs_bps must exceed minimum buffer."""


def passes_consumption_rule(ev_after_costs_bps: float, min_edge_buffer_bps: float) -> bool:
    """Return True iff expected edge after costs exceeds the minimum buffer (do not place otherwise)."""
    return ev_after_costs_bps > min_edge_buffer_bps
