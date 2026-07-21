"""Unit tests for the rolling-Kelly estimator (SPEC-009 S4.3 "the learner")."""

from __future__ import annotations

from risk.hl_kelly_estimator import KellyStats, estimate_kelly_stats


def test_below_threshold_returns_none() -> None:
    assert estimate_kelly_stats([1.0, -1.0, 2.0], min_trades=5) is None


def test_all_winners_returns_none() -> None:
    assert estimate_kelly_stats([1.0, 2.0, 1.5], min_trades=3) is None


def test_all_losers_returns_none() -> None:
    assert estimate_kelly_stats([-1.0, -2.0, -0.5], min_trades=3) is None


def test_exact_threshold_mix_computes_stats() -> None:
    # 2 wins (1.0, 2.0), 1 loss (-1.0) — win_rate/avg_win_r/avg_loss_r all positive.
    stats = estimate_kelly_stats([1.0, 2.0, -1.0], min_trades=3)
    assert stats == KellyStats(win_rate=2 / 3, avg_win_r=1.5, avg_loss_r=1.0, count=3)


def test_avg_loss_r_is_positive_magnitude() -> None:
    stats = estimate_kelly_stats([1.0, -2.0], min_trades=2)
    assert stats is not None
    assert stats.avg_loss_r == 2.0


def test_series_longer_than_min_trades_uses_most_recent_window() -> None:
    # Head = most-recent-first. Recent window (first 3) is all winners -> no
    # losers in-window -> None, even though the full series has losers.
    all_winners_recent = [1.0, 2.0, 1.5, -1.0, -1.0]
    assert estimate_kelly_stats(all_winners_recent, min_trades=3) is None

    # Same trailing losers, but now inside the recent window -> stats compute
    # from exactly that head slice (count == min_trades, not len(series)).
    losers_now_recent = [1.0, 2.0, -1.0, -1.0, -1.0]
    stats = estimate_kelly_stats(losers_now_recent, min_trades=3)
    assert stats is not None
    assert stats.count == 3
    assert stats.win_rate == 2 / 3
