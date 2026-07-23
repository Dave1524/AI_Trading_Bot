"""HL end-of-day trade analysis — one frozen snapshot per Amsterdam day.

Composes two authoritative sources over the same Amsterdam day window:
  - performance.get_daily_performance (Redis trade_log + hl_fills): money summary
    and per-symbol / per-setup USD PnL — already closed-only and fee-aware.
  - journal_repo.get_journal_rows_in_window (hl_trade_journal, variant='live'):
    realized_R distribution, hold time, exit-reason mix — fields that are NOT NULL
    in the journal but only intermittently mirrored into trade_log.

Every helper is fail-safe at the boundary: a missing/erroring journal DB degrades
the R-block to zeros while the money summary still computes, and a fully empty day
yields an all-zero snapshot rather than raising (a quiet day must not crash the job).
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from datetime import date as Date
from typing import Callable, Iterable

from dashboard_api.models.hl_daily_analysis_models import (
    GroupPnl,
    HLDailyAnalysisResponse,
    HLDailyAnalysisSummary,
    RMultipleDistribution,
    StopBreakdown,
)
from dashboard_api.models.hl_performance_models import HLPerformanceTrade
from dashboard_api.services.hl import performance
from dashboard_api.services.hl.performance import AMSTERDAM_TZ, amsterdam_day_bounds, parse_date
from dashboard_api.services.hl.scorecard_service import sharpe
from redis_layer import keys
from redis_layer.operations import RedisOperations
from storage import journal_repo
from storage.database import DatabaseManager

# exit_reason values the executor writes; anything else falls into StopBreakdown.other.
_ENTRY_STOP = "stop_hit"
_TIME_STOP = "time_stop"
_TRAIL_STOPS = ("ratchet_stop", "breakeven_stop", "trailing_stop")
_TARGET = "target_hit"
_REVERSAL = "reversal_signal"
_MANUAL = ("manual_close", "flatten")
_KNOWN_REASONS = {_ENTRY_STOP, _TIME_STOP, _TARGET, _REVERSAL, *_TRAIL_STOPS, *_MANUAL}


def get_daily_analysis(
    ops: RedisOperations | None,
    db: DatabaseManager | None,
    requested_date: str | None,
    *,
    now_ms: int = 0,
) -> HLDailyAnalysisResponse:
    """Stored snapshot for the date if one exists, else a live recompute.

    Past days resolve to their frozen 23:55 snapshot; today (pre-snapshot) and any
    un-snapshotted day recompute live from SQLite + Redis.
    """
    day = parse_date(requested_date)
    stored = read_snapshot(ops, day.isoformat())
    if stored is not None:
        return stored
    return compute_daily_analysis(ops, db, day, generated_at_ms=now_ms)


def read_snapshot(ops: RedisOperations | None, date_iso: str) -> HLDailyAnalysisResponse | None:
    """Return the frozen snapshot for an Amsterdam date, or None if absent/unreadable."""
    if ops is None:
        return None
    try:
        raw = ops.string_get(keys.hl_daily_analysis(date_iso))
        if not raw:
            return None
        return HLDailyAnalysisResponse.model_validate_json(raw)
    except Exception:
        return None


def compute_daily_analysis(
    ops: RedisOperations | None,
    db: DatabaseManager | None,
    day: Date,
    *,
    generated_at_ms: int = 0,
) -> HLDailyAnalysisResponse:
    """Compute the full analysis for one Amsterdam day from live sources."""
    start_ms, end_ms = amsterdam_day_bounds(day)
    perf = performance.get_daily_performance(ops, day.isoformat(), limit=1_000_000)
    closed = [t for t in perf.trades if t.status == "closed"]

    journal_rows = _safe_journal_rows(db, start_ms, end_ms)
    r_series = [_as_float(row.get("realized_R")) for row in journal_rows]
    holds = [_as_float(row.get("time_in_trade_sec")) for row in journal_rows]
    reasons = Counter(str(row.get("exit_reason") or "unknown") for row in journal_rows)
    r_net, sharpe_net, fee_drag_r = _net_r_block(journal_rows)

    return HLDailyAnalysisResponse(
        date=day.isoformat(),
        timezone=AMSTERDAM_TZ,
        dayStartMs=start_ms,
        dayEndMs=end_ms,
        generatedAtMs=generated_at_ms,
        summary=_summary(perf.summary),
        rMultiple=_r_distribution(r_series),
        sharpe=sharpe(r_series),
        rMultipleNet=r_net,
        sharpeNet=sharpe_net,
        feeDragR=fee_drag_r,
        avgHoldSec=statistics.fmean(holds) if holds else 0.0,
        exitReasons=dict(reasons),
        stopBreakdown=_stop_breakdown(reasons),
        bySetup=_group_pnl(closed, lambda t: t.setupId or "unknown"),
        bySymbol=_group_pnl(closed, lambda t: t.symbol or "?"),
    )


def _safe_journal_rows(db: DatabaseManager | None, start_ms: int, end_ms: int) -> list[dict]:
    if db is None:
        return []
    try:
        return journal_repo.get_journal_rows_in_window(db, start_ms, end_ms, variant="live")
    except Exception:
        return []


def _summary(perf_summary) -> HLDailyAnalysisSummary:
    trades = perf_summary.trades
    return HLDailyAnalysisSummary(
        netPnlUsd=perf_summary.netPnlUsd,
        grossPnlUsd=perf_summary.grossPnlUsd,
        totalFeesUsd=perf_summary.totalFeesUsd,
        fundingUsd=perf_summary.fundingUsd,
        trades=trades,
        wins=perf_summary.wins,
        losses=perf_summary.losses,
        winRate=perf_summary.wins / trades if trades else 0.0,
        source=perf_summary.source,
    )


def _r_distribution(series: list[float]) -> RMultipleDistribution:
    if not series:
        return RMultipleDistribution(count=0, avg=0.0, min=0.0, max=0.0, median=0.0)
    return RMultipleDistribution(
        count=len(series),
        avg=statistics.fmean(series),
        min=min(series),
        max=max(series),
        median=statistics.median(series),
    )


def _net_r_block(
    journal_rows: list[dict],
) -> tuple[RMultipleDistribution | None, float | None, float | None]:
    """Net-of-fee R headline for the day, from rows carrying a ``net_realized_R``.

    Rows with a NULL net (pre-A2, pre-backfill) are skipped, so the block is
    automatically live/backfilled-only. Returns (None, None, None) when no row has
    a net value — the UI then shows "net n/a" instead of a false 0.0.

    ``feeDragR`` is the average per-trade fee drag in R = mean(gross) − mean(net)
    over the *paired* rows (a row that has net also has its own gross), i.e. the
    mean fee-in-R toll the day paid.
    """
    pairs = [
        (_as_float(row.get("realized_R")), float(net))
        for row in journal_rows
        if (net := row.get("net_realized_R")) is not None
    ]
    if not pairs:
        return None, None, None
    net_series = [net for _, net in pairs]
    sharpe_net = sharpe(net_series) if len(net_series) >= 2 else None
    fee_drag_r = statistics.fmean(g for g, _ in pairs) - statistics.fmean(net_series)
    return _r_distribution(net_series), sharpe_net, fee_drag_r


def _stop_breakdown(reasons: Counter) -> StopBreakdown:
    known = sum(reasons[r] for r in _KNOWN_REASONS)
    return StopBreakdown(
        entryStop=reasons.get(_ENTRY_STOP, 0),
        timeStop=reasons.get(_TIME_STOP, 0),
        trailStop=sum(reasons.get(r, 0) for r in _TRAIL_STOPS),
        target=reasons.get(_TARGET, 0),
        reversal=reasons.get(_REVERSAL, 0),
        manual=sum(reasons.get(r, 0) for r in _MANUAL),
        other=sum(reasons.values()) - known,
    )


def _group_pnl(
    closed: Iterable[HLPerformanceTrade],
    key: Callable[[HLPerformanceTrade], str],
) -> list[GroupPnl]:
    """Group closed trades into USD-PnL buckets, best net PnL first."""
    groups: dict[str, list[HLPerformanceTrade]] = defaultdict(list)
    for trade in closed:
        groups[key(trade)].append(trade)
    rows = [
        GroupPnl(
            key=name,
            trades=len(trades),
            netPnlUsd=sum(t.netPnlUsd for t in trades),
            winRate=sum(1 for t in trades if t.netPnlUsd > 0) / len(trades),
        )
        for name, trades in groups.items()
    ]
    rows.sort(key=lambda g: g.netPnlUsd, reverse=True)
    return rows


def _as_float(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
