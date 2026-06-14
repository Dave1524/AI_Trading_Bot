"""HL trade-journal summary service — per-setup / per-regime R-expectancy.

Reads the hl_trade_journal SQLite table only (no Redis). Fail-safe: a missing DB
handle or any query error yields an empty summary so the route never 500s.
Sub-floor reversal_signal churn is excluded from attribution via
DEFAULT_CHURN_MIN_HOLD_SEC (see journal_repo._attribution_where / DOC-010 #43).
SPEC-009 S7.
"""

from __future__ import annotations

from dashboard_api.models.hl_journal_models import (
    JournalSummary,
    RegimeExpectancy,
    SetupExpectancy,
)
from storage import journal_repo
from storage.database import DatabaseManager


def get_summary(db: DatabaseManager | None, since_ts: int | None = None) -> JournalSummary:
    """Build the setup + regime expectancy summary from SQLite."""
    if db is None:
        return _empty(since_ts)
    churn_floor = journal_repo.DEFAULT_CHURN_MIN_HOLD_SEC
    try:
        setup_rows = journal_repo.get_expectancy_by_setup(db, since_ts, min_hold_sec=churn_floor)
        regime_rows = journal_repo.get_expectancy_by_regime(db, since_ts, min_hold_sec=churn_floor)
    except Exception:
        return _empty(since_ts)

    by_setup = [_setup_model(row) for row in setup_rows]
    by_regime = [_regime_model(row) for row in regime_rows]
    return JournalSummary(
        by_setup=by_setup,
        by_regime=by_regime,
        total_trades=sum(s.count for s in by_setup),
        since_ts=since_ts,
    )


def _empty(since_ts: int | None) -> JournalSummary:
    return JournalSummary(by_setup=[], by_regime=[], total_trades=0, since_ts=since_ts)


def _setup_model(row: dict) -> SetupExpectancy:
    return SetupExpectancy(
        setup_id=row.get("setup_id") or "unknown",
        count=int(row.get("count") or 0),
        avg_realized_R=_as_float(row.get("avg_realized_R")),
        avg_mae_R=_as_float(row.get("avg_mae_R")),
        avg_mfe_R=_as_float(row.get("avg_mfe_R")),
        win_rate=_as_float(row.get("win_rate")),
    )


def _regime_model(row: dict) -> RegimeExpectancy:
    return RegimeExpectancy(
        regime=row.get("regime") or "unknown",
        count=int(row.get("count") or 0),
        avg_realized_R=_as_float(row.get("avg_realized_R")),
        avg_mae_R=_as_float(row.get("avg_mae_R")),
        avg_mfe_R=_as_float(row.get("avg_mfe_R")),
        win_rate=_as_float(row.get("win_rate")),
    )


def _as_float(value: object) -> float:
    return float(value) if value is not None else 0.0
