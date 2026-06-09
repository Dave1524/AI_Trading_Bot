"""Monte-Carlo risk-of-ruin simulation (SPEC-009 S11.2).

Draws ``n_sims`` independent equity paths of ``n_trades`` Bernoulli trades from a
measured ``(win_rate, avg_win_r, avg_loss_r)`` edge, each trade compounding the
equity by +avg_win_r/-avg_loss_r R at ``risk_pct`` per R. Reports the distribution
of peak-relative max drawdown and losing-streak length, and the ruin probabilities
that the pre-live gate checks against SPEC-009 S11.2:

    P(drawdown > 10%) < 0.05   AND   P(drawdown > 20%) < 0.01   AND   P(ruin@50%) < 0.001

``p_ruin_Xpct`` is the fraction of sims whose **peak-relative** max drawdown exceeds
X% — the standard, conservative survival metric (always >= a start-relative loss
measure, so it never understates ruin). Pure + reproducible (AC-13): no I/O, no
Redis; identical ``seed`` -> identical ``MCResult``. HL-track only — does NOT share
code with the Polymarket ``learner.monte_carlo_runner`` (which imports ``contracts``).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class MCResult:
    """Risk-of-ruin summary over ``n_sims`` equity paths. SPEC-009 S11.2."""

    n_sims: int
    n_trades: int
    win_rate: float
    avg_win_r: float
    avg_loss_r: float
    risk_pct: float
    ev_per_trade_r: float       # gross EV in R per trade [S7.1]
    median_drawdown_r: float    # median max drawdown across sims, in R units
    p95_drawdown_r: float       # 95th-pctile max drawdown, in R
    p99_drawdown_r: float       # 99th-pctile max drawdown, in R
    p_ruin_10pct: float         # P(peak-relative max drawdown > 10%)
    p_ruin_20pct: float         # P(peak-relative max drawdown > 20%)
    p_ruin_50pct: float         # P(peak-relative max drawdown >= 50%) = ruin
    median_streak: float        # median max losing-streak length
    p99_streak: float           # 99th-pctile max losing-streak length


class MonteCarloValidator:
    """Vectorized risk-of-ruin Monte Carlo. SPEC-009 S11.2."""

    def __init__(self, seed: int = 42) -> None:
        self._seed = seed

    def simulate(
        self,
        win_rate: float,
        avg_win_r: float,
        avg_loss_r: float,
        risk_pct: float,
        n_trades: int,
        n_sims: int = 10_000,
    ) -> MCResult:
        """Run ``n_sims`` paths of ``n_trades`` trades; summarize ruin risk."""
        _validate(win_rate, risk_pct, n_trades, n_sims)

        max_drawdown, max_streak = self._run_paths(
            win_rate, avg_win_r, avg_loss_r, risk_pct, n_trades, n_sims
        )
        drawdown_r = max_drawdown / risk_pct
        return MCResult(
            n_sims=n_sims,
            n_trades=n_trades,
            win_rate=win_rate,
            avg_win_r=avg_win_r,
            avg_loss_r=avg_loss_r,
            risk_pct=risk_pct,
            ev_per_trade_r=win_rate * avg_win_r - (1.0 - win_rate) * avg_loss_r,
            median_drawdown_r=float(np.percentile(drawdown_r, 50)),
            p95_drawdown_r=float(np.percentile(drawdown_r, 95)),
            p99_drawdown_r=float(np.percentile(drawdown_r, 99)),
            p_ruin_10pct=float(np.mean(max_drawdown > 0.10)),
            p_ruin_20pct=float(np.mean(max_drawdown > 0.20)),
            p_ruin_50pct=float(np.mean(max_drawdown >= 0.50)),
            median_streak=float(np.median(max_streak)),
            p99_streak=float(np.percentile(max_streak, 99)),
        )

    def _run_paths(
        self,
        win_rate: float,
        avg_win_r: float,
        avg_loss_r: float,
        risk_pct: float,
        n_trades: int,
        n_sims: int,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Return (max_drawdown_fraction, max_losing_streak) per sim."""
        rng = np.random.default_rng(self._seed)
        wins = rng.random((n_sims, n_trades)) < win_rate
        pnl = np.where(wins, avg_win_r * risk_pct, -avg_loss_r * risk_pct)

        # Clamp so a >100% loss bankrupts (equity floor 0) rather than going negative.
        growth = np.maximum(1.0 + pnl, 0.0)
        equity = np.cumprod(growth, axis=1)
        # Prepend the starting equity (1.0) so drawdown is measured from the open.
        equity = np.hstack([np.ones((n_sims, 1)), equity])

        peak = np.maximum.accumulate(equity, axis=1)
        drawdown = (peak - equity) / peak
        max_drawdown = drawdown.max(axis=1)
        return max_drawdown, _max_losing_streak(~wins)


def _max_losing_streak(losses: np.ndarray) -> np.ndarray:
    """Longest run of consecutive losses per sim row. SPEC-009 S11.2 (streak risk)."""
    n_sims = losses.shape[0]
    current = np.zeros(n_sims, dtype=np.int64)
    longest = np.zeros(n_sims, dtype=np.int64)
    for col in losses.T:
        current = np.where(col, current + 1, 0)
        longest = np.maximum(longest, current)
    return longest


def _validate(win_rate: float, risk_pct: float, n_trades: int, n_sims: int) -> None:
    if n_sims < 1:
        raise ValueError(f"n_sims must be >= 1, got {n_sims}")
    if n_trades < 1:
        raise ValueError(f"n_trades must be >= 1, got {n_trades}")
    if not 0.0 <= win_rate <= 1.0:
        raise ValueError(f"win_rate must be in [0, 1], got {win_rate}")
    if risk_pct <= 0.0:
        raise ValueError(f"risk_pct must be > 0, got {risk_pct}")
