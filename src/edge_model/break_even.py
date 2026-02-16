"""STRAT-003: Break-even probability and EV validation for binary payoff."""

from typing import Any


def p_break_even(expected_cost_bps: float, payoff_fraction: float) -> float:
    """Break-even win probability given cost in bps and binary payoff fraction.

    Binary: win pays payoff_fraction (e.g. 0.9), lose pays -1. Cost c (in bps) is
    applied each trade. Net win = payoff_fraction - c/10000, net loss = -1 - c/10000.
    EV = p * (payoff_fraction - c) - (1-p) * (1 + c) with c = cost_bps/10000.
    Solve EV = 0 => p = (1 + c) / (1 + payoff_fraction).
    Polymarket payoff structure may need calibration (spec §10 Q1).
    """
    c = expected_cost_bps / 10_000.0
    return (1.0 + c) / (1.0 + payoff_fraction)


def ev_ok(
    probability: float,
    expected_cost_bps: float,
    cost_config: Any,
) -> bool:
    """Return True iff probability > p_break_even(expected_cost_bps). Reject signal if False."""
    payoff = getattr(cost_config, "payoff_fraction", 0.9)
    p_be = p_break_even(expected_cost_bps, payoff)
    return probability > p_be
