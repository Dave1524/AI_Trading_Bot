"""HL strategy scorecard — 4-pillar edge per (setup_id, regime) + ComputedMetrics.

Reads the hl_trade_journal SQLite table only (no Redis). The repo supplies the
four pillars via cheap SQL aggregations (journal_repo.get_scorecard_rows); this
service computes the canonical ComputedMetrics (sharpe / sortino / maxdd /
risk_score) OFF the critical path, in pure Python, from the ordered realized_R
series per group (journal_repo.get_trade_series_by_setup_regime).

Fail-safe at the boundary: a missing DB handle or any query error yields an empty
ScorecardResponse so the route never 500s (mirrors journal_service._empty).

Regime semantics: stratification is by the journal's close-time `regime` column
(M2.1 fork B). KNOWN DEBT — a trade that entered TRENDING and closed RANGE is
attributed to RANGE. Entry-regime attribution (fork A) needs a schema migration +
executor write-path change and is deferred; see the brief.

Variant: 'live' (the main paper-execution arm, NOT real money) is the default so
the scorecard is never polluted by 'shadow_trail' outcomes. 'all' spans both arms.
M2.1.
"""

from __future__ import annotations

import math
import statistics

from dashboard_api.models.hl_journal_models import ScorecardResponse, ScorecardRow
from storage import journal_repo
from storage.database import DatabaseManager

# --- risk_score weights + bands (config-able constants, not scattered literals) -
#
# risk_score is an EDGE-QUALITY score in [0, 100]: HIGHER = healthier strategy
# (good win rate + payoff + enough sample, shallow drawdown). It is a distinct
# concept from the M2.4 ribbon's session-RISK score (where high = danger) — do
# not conflate them. Pure function of (win_rate, rr_ratio, maxdd, count) only.
_W_WIN_RATE = 0.40
_W_RR = 0.30
_W_SAMPLE = 0.20
_W_DRAWDOWN = 0.10
_RR_FULL_CREDIT = 3.0      # rr_ratio at/above this scores full marks on that pillar
_SAMPLE_FULL_CREDIT = 30.0  # trades for full sample-confidence credit
_DRAWDOWN_FULL_PENALTY_R = 5.0  # maxdd (R) at/above this zeroes the drawdown pillar

# 3-band classification (edge-quality polarity: high score is good/safe).
_BAND_SAFE_MIN = 70.0
_BAND_MODERATE_MIN = 40.0


def sharpe(series: list[float]) -> float:
    """Mean / sample-stdev of the per-trade R series. 0.0 when N<2 or stdev==0.

    Risk-free = 0 (paper). NOT annualized — this is a per-trade R Sharpe-like
    ratio over the trade sequence, comparable across strategies on the same
    journal, not a calendar-annualized figure.
    """
    if len(series) < 2:
        return 0.0
    sd = statistics.stdev(series)
    if sd == 0.0:
        return 0.0
    return statistics.fmean(series) / sd


def sortino(series: list[float]) -> float:
    """Mean / downside-deviation of the R series. 0.0 when N<2 or no downside.

    Downside deviation uses the same ddof=1 denominator as ``sharpe``:
    sqrt( sum(min(r,0)^2) / (N-1) ). 0.0 when there are no losing trades (no
    infinite Sortino).
    """
    if len(series) < 2:
        return 0.0
    downside_sq = sum(min(r, 0.0) ** 2 for r in series)
    dd = math.sqrt(downside_sq / (len(series) - 1))
    if dd == 0.0:
        return 0.0
    return statistics.fmean(series) / dd


def max_drawdown(series: list[float]) -> float:
    """Max peak-to-trough drawdown of the cumulative-R curve, in R (always >= 0)."""
    if not series:
        return 0.0
    cum = 0.0
    peak = float("-inf")
    mdd = 0.0
    for r in series:
        cum += r
        peak = max(peak, cum)
        mdd = max(mdd, peak - cum)
    return mdd


def risk_score(*, win_rate: float, rr_ratio: float, maxdd: float, count: int) -> float:
    """Edge-quality score in [0, 100] (higher = healthier). Pure, documented.

    Weighted blend of the four pillars, each normalized to [0, 1]:
      - win_rate            (already 0..1)
      - rr_ratio            min(rr_ratio / _RR_FULL_CREDIT, 1)
      - sample confidence   min(count / _SAMPLE_FULL_CREDIT, 1)
      - drawdown health     max(0, 1 - maxdd / _DRAWDOWN_FULL_PENALTY_R)
    """
    win_term = _clamp01(win_rate)
    rr_term = _clamp01(rr_ratio / _RR_FULL_CREDIT) if _RR_FULL_CREDIT else 0.0
    sample_term = _clamp01(count / _SAMPLE_FULL_CREDIT) if _SAMPLE_FULL_CREDIT else 0.0
    dd_term = _clamp01(1.0 - maxdd / _DRAWDOWN_FULL_PENALTY_R) if _DRAWDOWN_FULL_PENALTY_R else 0.0
    composite = (
        _W_WIN_RATE * win_term
        + _W_RR * rr_term
        + _W_SAMPLE * sample_term
        + _W_DRAWDOWN * dd_term
    )
    return round(max(0.0, min(100.0, composite * 100.0)), 2)


def risk_band(score: float) -> str:
    """3-band label for an edge-quality score: safe / moderate / elevated."""
    if score >= _BAND_SAFE_MIN:
        return "safe"
    if score >= _BAND_MODERATE_MIN:
        return "moderate"
    return "elevated"


def get_scorecard(
    db: DatabaseManager | None,
    since_ts: int | None = None,
    variant: str = "live",
) -> ScorecardResponse:
    """Assemble the per-(setup_id, regime) scorecard from the journal.

    ``variant`` ∈ {'live', 'shadow_trail', 'all'}; 'all' maps to no SQL variant
    filter. Pillars come from one GROUP BY; ComputedMetrics from the ordered R
    series. Fail-safe → empty on db None / query error.
    """
    if db is None:
        return _empty(since_ts, variant)
    sql_variant = None if variant == "all" else variant
    churn_floor = journal_repo.DEFAULT_CHURN_MIN_HOLD_SEC
    try:
        pillar_rows = journal_repo.get_scorecard_rows(
            db, since_ts, min_hold_sec=churn_floor, variant=sql_variant
        )
        series_by_group = journal_repo.get_trade_series_by_setup_regime(
            db, since_ts, min_hold_sec=churn_floor, variant=sql_variant
        )
    except Exception:
        return _empty(since_ts, variant)

    rows = [_row_model(row, series_by_group) for row in pillar_rows]
    return ScorecardResponse(
        rows=rows,
        total_trades=sum(r.count for r in rows),
        since_ts=since_ts,
        variant=variant,
    )


def _empty(since_ts: int | None, variant: str) -> ScorecardResponse:
    return ScorecardResponse(rows=[], total_trades=0, since_ts=since_ts, variant=variant)


def _row_model(
    row: dict,
    series_by_group: dict[tuple[str | None, str | None], list[float]],
) -> ScorecardRow:
    setup_id = row.get("setup_id") or "unknown"
    raw_regime = row.get("regime")
    avg_win_R = _as_float(row.get("avg_win_R"))
    avg_loss_R = _as_float(row.get("avg_loss_R"))
    win_rate = _as_float(row.get("win_rate"))
    count = int(row.get("count") or 0)

    series = series_by_group.get((row.get("setup_id"), raw_regime), [])
    mdd = max_drawdown(series)
    rr = (avg_win_R / abs(avg_loss_R)) if avg_loss_R < 0 else 0.0

    return ScorecardRow(
        setup_id=setup_id,
        regime=raw_regime or "unknown",
        avg_risk_pct=_as_float(row.get("avg_risk_pct")),
        avg_risk_usd=_as_float(row.get("avg_risk_usd")),
        win_rate=win_rate,
        avg_win_R=avg_win_R,
        avg_loss_R=avg_loss_R,
        rr_ratio=rr,
        avg_mae_R=_as_float(row.get("avg_mae_R")),
        avg_mfe_R=_as_float(row.get("avg_mfe_R")),
        count=count,
        equity_R=_as_float(row.get("equity_R")),
        avg_realized_R=_as_float(row.get("avg_realized_R")),
        avg_net_realized_R=_as_optional_float(row.get("avg_net_realized_R")),
        sharpe=sharpe(series),
        sortino=sortino(series),
        maxdd=mdd,
        risk_score=risk_score(win_rate=win_rate, rr_ratio=rr, maxdd=mdd, count=count),
    )


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _as_float(value: object) -> float:
    return float(value) if value is not None else 0.0


def _as_optional_float(value: object) -> float | None:
    """None-preserving float cast — a NULL net AVG stays None (renders 'net n/a')."""
    return float(value) if value is not None else None
