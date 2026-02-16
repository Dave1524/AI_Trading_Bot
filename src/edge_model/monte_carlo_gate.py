"""STRAT-003: Go-live gate — Monte Carlo 95th percentile EV must be positive."""


def monte_carlo_gate_passed(ev_95th_percentile: float) -> bool:
    """Return True iff go-live is allowed: 95th percentile EV > 0 (AC-04, AC-06)."""
    return ev_95th_percentile > 0.0
