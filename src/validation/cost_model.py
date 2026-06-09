"""Cost-adjusted net expectancy in R-units (SPEC-009 S5.1, S7).

Pure formula, zero I/O (AC-13). Converts per-trade slippage, taker fees, and
funding from basis points into R-multiples using the stop distance, then nets
them off the gross expectancy. This is the screen that replaces "Reward:Risk >=
2:1" with positive *net* expectancy (SPEC-009 S7).
"""

from __future__ import annotations

from dataclasses import dataclass

_BPS_PER_UNIT = 10_000.0


@dataclass(frozen=True)
class NetExpectancyResult:
    """Expectancy decomposition in R-units. SPEC-009 S7."""

    gross_ev_r: float       # win_rate*avg_win_r - loss_rate*avg_loss_r  [S7.1]
    cost_r: float           # total round-trip cost expressed in R
    net_ev_r: float         # gross_ev_r - cost_r
    net_ev_positive: bool   # net_ev_r > 0 (the viability gate)


class CostAdjustedExpectancy:
    """Net-of-costs expectancy screen (SPEC-009 S5.1, S7)."""

    @staticmethod
    def compute(
        win_rate: float,
        avg_win_r: float,
        avg_loss_r: float,
        entry_slip_bps: float,
        stop_slip_bps: float,
        target_slip_bps: float,
        fee_bps: float,
        avg_funding_bps: float,
        stop_distance_pct: float,
    ) -> NetExpectancyResult:
        """Return the gross/cost/net expectancy decomposition in R-units.

        ``fee_bps`` is the per-side taker fee (charged on entry and on exit).
        ``stop_distance_pct`` = |entry - stop| / entry, used to convert bps to R
        (1 R = stop_distance_pct of price). Raises ValueError if it is <= 0.
        """
        if stop_distance_pct <= 0:
            raise ValueError(f"stop_distance_pct must be > 0, got {stop_distance_pct}")

        gross_ev_r = _expectancy_r(win_rate, avg_win_r, avg_loss_r)
        cost_r = _cost_in_r(
            win_rate=win_rate,
            entry_slip_bps=entry_slip_bps,
            stop_slip_bps=stop_slip_bps,
            target_slip_bps=target_slip_bps,
            fee_bps=fee_bps,
            avg_funding_bps=avg_funding_bps,
            stop_distance_pct=stop_distance_pct,
        )
        net_ev_r = gross_ev_r - cost_r
        return NetExpectancyResult(
            gross_ev_r=gross_ev_r,
            cost_r=cost_r,
            net_ev_r=net_ev_r,
            net_ev_positive=net_ev_r > 0,
        )


def _expectancy_r(win_rate: float, avg_win_r: float, avg_loss_r: float) -> float:
    """Gross expectancy in R. SPEC-009 S7.1."""
    return win_rate * avg_win_r - (1.0 - win_rate) * avg_loss_r


def _cost_in_r(
    win_rate: float,
    entry_slip_bps: float,
    stop_slip_bps: float,
    target_slip_bps: float,
    fee_bps: float,
    avg_funding_bps: float,
    stop_distance_pct: float,
) -> float:
    """Probability-weighted round-trip cost in R. SPEC-009 S5.1 cost model."""
    entry_cost_bps = entry_slip_bps + fee_bps
    exit_win_bps = target_slip_bps + fee_bps + avg_funding_bps
    exit_loss_bps = stop_slip_bps + fee_bps + avg_funding_bps
    expected_exit_bps = win_rate * exit_win_bps + (1.0 - win_rate) * exit_loss_bps
    total_cost_bps = entry_cost_bps + expected_exit_bps
    return total_cost_bps / _BPS_PER_UNIT / stop_distance_pct
