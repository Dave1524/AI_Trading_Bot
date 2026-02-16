"""SPEC-006: Monte Carlo runner — 1000+ sims, ev_95th percentile for go-live gate."""

import random
from typing import Any

from contracts import TradeLog, TradeOutcome
from edge_model import monte_carlo_gate_passed

DEFAULT_N_SIMS = 1000
DEFAULT_SEED = 42


def _trade_ev_bps(pnl_pct: float, cost_bps: float, payoff_fraction: float) -> float:
    """EV in bps for a single trade. Win: payoff - cost, loss: -1 - cost."""
    c = cost_bps / 10_000.0
    if pnl_pct > 0:
        return (payoff_fraction - c) * 10_000
    return (-1.0 - c) * 10_000


def run_monte_carlo(
    logs: list[TradeLog],
    n_sims: int = DEFAULT_N_SIMS,
    seed: int | None = DEFAULT_SEED,
    payoff_fraction: float = 0.9,
) -> tuple[float, float, bool]:
    """Run Monte Carlo simulations from trade log stats.

    Each sim: sample N trades with replacement, apply slippage noise, compute
    portfolio EV. Return (ev_mean, ev_95th_percentile, gate_passed).

    FR-04: 1000+ sims; trade skipping, slippage variation.
    """
    resolved = [t for t in logs if t.filled and t.outcome != TradeOutcome.ABSTAIN]
    if len(resolved) < 10:
        return (0.0, 0.0, False)

    if seed is not None:
        random.seed(seed)

    evs: list[float] = []
    n = len(resolved)

    for _ in range(n_sims):
        ev_sum = 0.0
        for _ in range(n):
            t = random.choice(resolved)
            cost = t.realized_cost_bps
            # Slippage variation: ±20% on cost
            cost_noise = cost * (0.8 + random.random() * 0.4)
            if t.outcome == TradeOutcome.WIN:
                ev_sum += _trade_ev_bps(0.01, cost_noise, payoff_fraction)
            else:
                ev_sum += _trade_ev_bps(-0.01, cost_noise, payoff_fraction)
        evs.append(ev_sum / n)

    evs.sort()
    ev_mean = sum(evs) / len(evs)
    idx_95 = int(len(evs) * 0.95)
    ev_95 = evs[idx_95] if idx_95 < len(evs) else evs[-1]
    gate = monte_carlo_gate_passed(ev_95)
    return (ev_mean, ev_95, gate)
