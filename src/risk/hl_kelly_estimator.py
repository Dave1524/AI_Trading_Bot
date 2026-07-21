"""SPEC-009 S4.3 "the learner": realized-R trade series -> KellyStats (or None).

Pure function — no DB/agent dependency. Feeds its output directly into
risk.hl_sizing.compute_size_from_stop's existing kelly_win_rate / kelly_avg_win_r /
kelly_avg_loss_r inputs; that calculator is untouched by this module.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class KellyStats:
    """Inputs for hl_sizing._kelly_units.

    avg_loss_r is a POSITIVE magnitude — NOT signed like
    journal_repo.get_scorecard_rows's avg_loss_R column, which would silently
    invert the Kelly fraction if fed straight in.
    """

    win_rate: float
    avg_win_r: float
    avg_loss_r: float
    count: int


def estimate_kelly_stats(realized_r_series: list[float], min_trades: int) -> KellyStats | None:
    """Roll the most-recent ``min_trades`` trades into a KellyStats, or None.

    ``realized_r_series`` is ordered most-recent-first (the same convention as
    journal_repo.get_recent_realized_r's ``ORDER BY exit_ts_ms DESC``), so the
    rolling window is the series' head — this keeps the estimate adapting to a
    strategy's current edge instead of being diluted forever by its earliest
    (often worst) trades.

    Returns None — never zero/NaN — when there are fewer than ``min_trades``
    samples, or the window has zero winners or zero losers (the
    b = avg_win/avg_loss ratio is undefined), matching hl_sizing.py's existing
    "None disables the Kelly cap" contract.
    """
    if len(realized_r_series) < min_trades:
        return None
    window = realized_r_series[:min_trades]
    wins = [r for r in window if r > 0]
    losses = [r for r in window if r < 0]
    if not wins or not losses:
        return None
    return KellyStats(
        win_rate=len(wins) / len(window),
        avg_win_r=sum(wins) / len(wins),
        avg_loss_r=abs(sum(losses) / len(losses)),
        count=len(window),
    )
