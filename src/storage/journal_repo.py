"""Trade-journal CRUD over the hl_trade_journal table (mirrors hl_fills_repo style).

Persists `ClosedTrade` records and computes per-setup / per-regime R-expectancy.
All functions are fail-safe at the boundary: callers wrap them in try/except if
they need to tolerate DB errors without crashing (e.g. the executor cycle).
SPEC-009 S2, S7.

NOT a promotion-metrics source (HL PR-25 slice 2 / P3 derivation-site survey):
every query below defaults ``variant="live"`` (or spans variants) and aggregates
across ALL matching rows regardless of ``run_id`` — the opposite of run-scoped.
They read ``realized_R`` (GROSS, price-space) for the live-book dashboard/
attribution use case, not ``net_realized_R``/``net_pnl_usd``. Promotion consumers
must go through ``backtest.run_metrics.load_completed_run_metrics`` (ONE
completed run's journal rows, net-of-fee, refusal-first) instead — do not repurpose
these functions for that job.
"""

from __future__ import annotations

import time

from exits.trade_journal import ClosedTrade
from storage.database import DatabaseManager

# A reversal_signal close held below the executor's min-hold floor is whipsaw
# churn — the same position torn down and rebuilt each ~1 s cycle, banking ~0 R
# while paying slippage. Post-fix the executor cannot emit one (same-side dedup +
# min_hold gate, fix-hl-mean-reversion-churn.md), so any sub-floor reversal is
# pre-fix noise that buries genuine edge. Attribution callers pass min_hold_sec
# to exclude it; get_journal_entries stays unfiltered as the raw audit trail.
# Mirrors the executor's min_hold_sec knob. See DOC-010 #43.
_CHURN_EXIT_REASON = "reversal_signal"
DEFAULT_CHURN_MIN_HOLD_SEC = 30.0


def _attribution_where(
    since_ts: int | None,
    min_hold_sec: float | None,
    variant: str | None = None,
) -> tuple[str, tuple]:
    """Compose the optional WHERE clause shared by the expectancy queries.

    ``variant`` ('live' for the paper-execution arm, 'shadow_trail' for the
    counterfactual arm) isolates one arm so its outcomes do not commingle with
    the other; None spans every arm. See M2.1 / DOC-010.
    """
    clauses: list[str] = []
    params: list[object] = []
    if since_ts is not None:
        clauses.append("exit_ts_ms >= ?")
        params.append(since_ts)
    if min_hold_sec is not None:
        clauses.append("NOT (exit_reason = ? AND time_in_trade_sec < ?)")
        params += [_CHURN_EXIT_REASON, min_hold_sec]
    if variant is not None:
        clauses.append("variant = ?")
        params.append(variant)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, tuple(params)


def insert_journal_entry(db: DatabaseManager, trade: ClosedTrade) -> None:
    """INSERT OR IGNORE a closed trade into hl_trade_journal. Does NOT commit.

    The UNIQUE(trade_id, variant) constraint makes this idempotent: re-inserting
    the same (trade_id, variant) pair is silently ignored.
    """
    db.execute(
        """
        INSERT OR IGNORE INTO hl_trade_journal
            (trade_id, symbol, side, entry_px, exit_px, entry_ts_ms, exit_ts_ms,
             time_in_trade_sec, capital_usd, risk_pct, r_unit, realized_R, net_realized_R,
             net_pnl_usd, fee_usd, funding_usd, accounting_source, mae_R, mfe_R,
             exit_reason, regime, setup_id, variant, run_id, n_exits, intervened, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trade.trade_id,
            trade.symbol,
            trade.side,
            trade.entry_px,
            trade.exit_px,
            trade.entry_ts_ms,
            trade.exit_ts_ms,
            trade.time_in_trade_sec,
            trade.capital_usd,
            trade.risk_pct,
            trade.r_unit,
            trade.realized_R,
            trade.net_realized_R,
            trade.net_pnl_usd,
            trade.fee_usd,
            trade.funding_usd,
            trade.accounting_source,
            trade.mae_R,
            trade.mfe_R,
            trade.exit_reason,
            trade.regime,
            trade.setup_id,
            trade.variant,
            trade.run_id,
            trade.n_exits,
            1 if trade.intervened else 0,
            time.time(),
        ),
    )


def get_expectancy_by_setup(
    db: DatabaseManager,
    since_ts: int | None = None,
    min_hold_sec: float | None = None,
) -> list[dict]:
    """Per-setup expectancy: count, avg realized/MAE/MFE in R, and win rate.

    ``avg_realized_R`` is GROSS (price-space) for the dashboard/attribution
    callers. ``avg_net_realized_R`` is the net-of-fee AVG that the allocator
    tilt consumes (A3): it is NULL for setups with no net rows (pre-A2 rows and
    shadow rows carry ``net_realized_R=NULL``, so ``AVG`` skips them — the net
    tilt is automatically live-only). ``count`` spans all rows (both columns).

    min_hold_sec (e.g. DEFAULT_CHURN_MIN_HOLD_SEC) excludes sub-floor
    reversal_signal churn — see _attribution_where.
    """
    where, params = _attribution_where(since_ts, min_hold_sec)
    cursor = db.execute(
        f"""
        SELECT setup_id,
               COUNT(*) AS count,
               AVG(realized_R) AS avg_realized_R,
               AVG(net_realized_R) AS avg_net_realized_R,
               AVG(mae_R) AS avg_mae_R,
               AVG(mfe_R) AS avg_mfe_R,
               SUM(CASE WHEN realized_R > 0 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS win_rate
        FROM hl_trade_journal
        {where}
        GROUP BY setup_id
        """,
        params,
    )
    return [dict(row) for row in cursor.fetchall()]


def get_expectancy_by_regime(
    db: DatabaseManager,
    since_ts: int | None = None,
    min_hold_sec: float | None = None,
) -> list[dict]:
    """Per-regime expectancy: count, avg realized/MAE/MFE in R.

    min_hold_sec excludes sub-floor reversal_signal churn — see
    _attribution_where.
    """
    where, params = _attribution_where(since_ts, min_hold_sec)
    cursor = db.execute(
        f"""
        SELECT regime,
               COUNT(*) AS count,
               AVG(realized_R) AS avg_realized_R,
               AVG(mae_R) AS avg_mae_R,
               AVG(mfe_R) AS avg_mfe_R,
               SUM(CASE WHEN realized_R > 0 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS win_rate
        FROM hl_trade_journal
        {where}
        GROUP BY regime
        """,
        params,
    )
    return [dict(row) for row in cursor.fetchall()]


def get_scorecard_rows(
    db: DatabaseManager,
    since_ts: int | None = None,
    min_hold_sec: float | None = None,
    variant: str | None = "live",
) -> list[dict]:
    """Per (setup_id, regime) 4-pillar aggregation for the strategy scorecard.

    One row per (setup_id, regime) carrying the four pillars — risk per trade
    (avg_risk_pct / avg_risk_usd), win rate, risk:reward (avg_win_R / avg_loss_R),
    sample size (count) — plus equity_R and avg_realized_R. The ComputedMetrics
    (sharpe / sortino / maxdd / risk_score) are derived in the service layer from
    the ordered R series (get_trade_series_by_setup_regime), not here.

    ``avg_realized_R`` is GROSS (price-space); ``avg_net_realized_R`` is the
    net-of-fee AVG (A4 fee-in-R surface). It is NULL for a group whose rows carry
    no net value (pre-A2 rows and shadow rows have ``net_realized_R=NULL``, so
    ``AVG`` skips them — the net figure is automatically live-only) and MUST reach
    the UI un-coalesced so a NULL-net setup renders "net n/a" rather than a false
    0.0. ``count`` spans all rows regardless of net.

    ``regime`` is the close-time regime column (KNOWN DEBT: a trade that flipped
    regime mid-hold is attributed to its close-time regime, not its entry regime —
    see M2.1 fork B in the brief). Defaults to variant='live' so the paper-arm
    numbers are never polluted by shadow_trail outcomes; pass None to span arms.
    avg_loss_R is coalesced to 0.0 when a group has no losers so a downstream
    R:R divide cannot blow up. min_hold_sec excludes sub-floor reversal churn.
    """
    where, params = _attribution_where(since_ts, min_hold_sec, variant)
    cursor = db.execute(
        f"""
        SELECT setup_id,
               regime,
               COUNT(*) AS count,
               AVG(realized_R) AS avg_realized_R,
               AVG(net_realized_R) AS avg_net_realized_R,
               SUM(realized_R) AS equity_R,
               AVG(mae_R) AS avg_mae_R,
               AVG(mfe_R) AS avg_mfe_R,
               AVG(risk_pct) AS avg_risk_pct,
               AVG(capital_usd * risk_pct) AS avg_risk_usd,
               SUM(CASE WHEN realized_R > 0 THEN 1 ELSE 0 END) * 1.0 / COUNT(*) AS win_rate,
               AVG(CASE WHEN realized_R > 0 THEN realized_R END) AS avg_win_R,
               COALESCE(AVG(CASE WHEN realized_R < 0 THEN realized_R END), 0.0) AS avg_loss_R
        FROM hl_trade_journal
        {where}
        GROUP BY setup_id, regime
        """,
        params,
    )
    return [dict(row) for row in cursor.fetchall()]


def get_trade_series_by_setup_regime(
    db: DatabaseManager,
    since_ts: int | None = None,
    min_hold_sec: float | None = None,
    variant: str | None = "live",
) -> dict[tuple[str | None, str | None], list[float]]:
    """Ordered realized_R series keyed by (setup_id, regime), oldest exit first.

    Feeds the off-critical-path ComputedMetrics (sharpe / sortino / maxdd), which
    need the trade-by-trade sequence the AVG aggregations discard. Same filters
    and variant default as get_scorecard_rows so the series and the pillars cover
    exactly the same row set.
    """
    where, params = _attribution_where(since_ts, min_hold_sec, variant)
    cursor = db.execute(
        f"""
        SELECT setup_id, regime, realized_R
        FROM hl_trade_journal
        {where}
        ORDER BY exit_ts_ms ASC
        """,
        params,
    )
    series: dict[tuple[str | None, str | None], list[float]] = {}
    for row in cursor.fetchall():
        key = (row["setup_id"], row["regime"])
        series.setdefault(key, []).append(float(row["realized_R"]))
    return series


def get_recent_realized_r(
    db: DatabaseManager,
    setup_id: str,
    n: int,
    variant: str | None = "live",
    min_hold_sec: float | None = DEFAULT_CHURN_MIN_HOLD_SEC,
) -> list[float]:
    """Most-recent ``n`` realized_R values for one setup_id, newest exit first.

    Feeds risk.hl_kelly_estimator.estimate_kelly_stats's rolling-window learner
    (SPEC-009 S4.3) — the LIMIT n keeps the read itself bounded on the same
    interval-aware cadence the caller throttles at. Extends _attribution_where's
    output with an explicit setup_id clause rather than duplicating the churn
    filter SQL.
    """
    where, where_params = _attribution_where(None, min_hold_sec, variant)
    clause = "setup_id = ?"
    where = f"{where} AND {clause}" if where else f"WHERE {clause}"
    cursor = db.execute(
        f"""
        SELECT realized_R
        FROM hl_trade_journal
        {where}
        ORDER BY exit_ts_ms DESC
        LIMIT ?
        """,
        (*where_params, setup_id, n),
    )
    return [float(row["realized_R"]) for row in cursor.fetchall()]


def get_journal_entries(
    db: DatabaseManager,
    since_ts: int | None = None,
    limit: int = 200,
) -> list[dict]:
    """Most-recent closed trades first; optional WHERE exit_ts_ms >= since_ts."""
    if since_ts is not None:
        cursor = db.execute(
            "SELECT * FROM hl_trade_journal WHERE exit_ts_ms >= ? ORDER BY exit_ts_ms DESC LIMIT ?",
            (since_ts, limit),
        )
    else:
        cursor = db.execute(
            "SELECT * FROM hl_trade_journal ORDER BY exit_ts_ms DESC LIMIT ?",
            (limit,),
        )
    return [dict(row) for row in cursor.fetchall()]


def get_journal_rows_in_window(
    db: DatabaseManager,
    start_ms: int,
    end_ms: int,
    variant: str | None = "live",
) -> list[dict]:
    """Closed trades whose exit falls in [start_ms, end_ms), oldest exit first.

    The R-multiple source for the end-of-day analysis: realized_R / time_in_trade_sec /
    exit_reason are NOT NULL here, unlike the trade_log mirror. Defaults to
    variant='live' so the paper-execution arm is never polluted by shadow_trail rows;
    pass None to span arms. No LIMIT — a single Amsterdam day is bounded.
    """
    clauses = ["exit_ts_ms >= ?", "exit_ts_ms < ?"]
    params: list[object] = [start_ms, end_ms]
    if variant is not None:
        clauses.append("variant = ?")
        params.append(variant)
    cursor = db.execute(
        f"SELECT * FROM hl_trade_journal WHERE {' AND '.join(clauses)} ORDER BY exit_ts_ms ASC",
        tuple(params),
    )
    return [dict(row) for row in cursor.fetchall()]


def clear_all_hl_journal(db: DatabaseManager) -> int:
    """DELETE all rows from hl_trade_journal. Safe if empty. Returns rowcount.

    Commits (mirrors hl_fills_repo.clear_all_hl_fills) so a paper reset leaves a
    clean attribution slate — fills and journal are cleared together.
    """
    cur = db.execute("DELETE FROM hl_trade_journal")
    db.commit()
    return int(cur.rowcount or 0)
