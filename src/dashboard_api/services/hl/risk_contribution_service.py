"""HL per-strategy risk-contribution view service (M3.3).

Reads open positions from Redis (hl:executor:positions via positions.py) and
per-setup metrics from the journal (SQLite), then assembles a RiskContributionResponse.

Design fork (simple-var): VaR estimate = open_notional × volatility_R × risk_pct.
Transparent, deterministic, no external deps. Labelled as an estimate in the model.

Fail-safe at the boundary: any error or missing DB/Redis → empty response, HTTP 200.
Read-only: never mutates trading state or calls the executor.

Grouping: ``hl:executor:positions`` records carry a ``setup_id`` field (written by the
executor at ``_position_payload``), so each row is keyed by the position's strategy.
A position that lacks one (legacy/partial record) degrades gracefully to its symbol so
the view never drops a position. Per-setup journal metrics join on this same setup_id.
"""

from __future__ import annotations

import math
import statistics
import time
from typing import Any

from allocator.config import AllocationConfig
from dashboard_api.models.hl_journal_models import (
    RiskContributionResponse,
    RiskContributionRow,
)
from dashboard_api.services.hl._safe import safe_float
from dashboard_api.services.hl.positions import load_all_open_positions
from redis_layer.keys import hl_allocator_config
from redis_layer.operations import RedisOperations
from storage import journal_repo
from storage.database import DatabaseManager


def get_risk_contribution(
    db: DatabaseManager | None,
    ops: RedisOperations | None,
    since_ts: int | None = None,
    variant: str = "live",
) -> RiskContributionResponse:
    """Assemble the per-strategy risk-contribution snapshot.

    Groups open positions by their ``setup_id`` (falling back to the symbol when a
    position lacks one). Enriches each row with volatility/risk metrics from the
    journal, joined on setup_id. Fail-safe: any error → empty response, HTTP 200.
    """
    as_of_ts = int(time.time() * 1000)
    try:
        return _build(db, ops, since_ts, variant, as_of_ts)
    except Exception:
        return _empty(variant, as_of_ts)


def _build(
    db: DatabaseManager | None,
    ops: RedisOperations | None,
    since_ts: int | None,
    variant: str,
    as_of_ts: int,
) -> RiskContributionResponse:
    if ops is None:
        return _empty(variant, as_of_ts)

    # --- open positions from Redis ---
    positions: dict[str, dict[str, Any]] = load_all_open_positions(ops)
    if not positions:
        return _empty(variant, as_of_ts)

    # --- allocator config (floor if missing) ---
    alloc_raw = ops.string_get(hl_allocator_config())
    alloc = AllocationConfig.from_json(alloc_raw)

    # --- per-setup journal metrics (best-effort; empty dict if db is None) ---
    metrics_by_setup: dict[str, dict[str, float]] = {}
    if db is not None:
        try:
            metrics_by_setup = _load_setup_metrics(db, since_ts, variant)
        except Exception:
            pass  # fail-safe: continue with empty metrics

    # --- compute total notional for concentration ---
    total_notional = sum(
        safe_float(pos.get("notionalUsd")) or 0.0 for pos in positions.values()
    )

    # --- assemble rows (one per open position, keyed by its strategy) ---
    rows: list[RiskContributionRow] = []
    for symbol, pos in positions.items():
        # Group by the position's strategy; fall back to symbol for a record that
        # predates setup_id on the position payload, so a position is never dropped.
        key = pos.get("setup_id") or symbol

        notional = safe_float(pos.get("notionalUsd")) or 0.0
        mark = safe_float(pos.get("markPrice")) or 0.0
        stop = safe_float(pos.get("stopPx"))

        # LIQ DIST: abs(mark - stop) / mark × 100 ; 0.0 when no stop.
        if stop is not None and mark > 0:
            liq_dist_pct = abs(mark - stop) / mark * 100.0
        else:
            liq_dist_pct = 0.0

        # Concentration within open portfolio.
        concentration_pct = (notional / total_notional * 100.0) if total_notional > 0 else 0.0

        # Per-setup metrics from journal (defaults when missing).
        m = metrics_by_setup.get(key, {})
        volatility_R = m.get("volatility_R", 0.0)
        risk_pct = m.get("risk_pct", 0.0)

        # Simple-var estimate (see module docstring).
        var_usd = notional * volatility_R * risk_pct

        rows.append(
            RiskContributionRow(
                setup_id=key,
                family=alloc.family_for(key),
                weight=alloc.weight_for(key),
                volatility_R=round(volatility_R, 4),
                risk_pct=round(risk_pct, 6),
                var_usd=round(max(0.0, var_usd), 4),
                concentration_pct=round(concentration_pct, 2),
                liq_dist_pct=round(liq_dist_pct, 4),
            )
        )

    portfolio_var_usd = sum(r.var_usd for r in rows)

    return RiskContributionResponse(
        rows=rows,
        portfolio_var_usd=round(max(0.0, portfolio_var_usd), 4),
        total_open_notional_usd=round(total_notional, 4),
        as_of_ts=as_of_ts,
        variant=variant,
    )


def _load_setup_metrics(
    db: DatabaseManager,
    since_ts: int | None,
    variant: str,
) -> dict[str, dict[str, float]]:
    """Load per-setup volatility_R and risk_pct from the trade journal.

    Returns a dict keyed by setup_id with:
      volatility_R: sample stddev of realized_R (0.0 when N < 2)
      risk_pct: average risk per trade (fraction of capital)

    The key is the journal's setup_id, which matches the setup_id _build now reads
    off each open position — so this dict is the primary per-strategy enrichment
    source (volatility_R / risk_pct feed the row and the simple-var estimate).
    """
    sql_variant: str | None = None if variant == "all" else variant
    churn_floor = journal_repo.DEFAULT_CHURN_MIN_HOLD_SEC

    rows = journal_repo.get_scorecard_rows(
        db, since_ts, min_hold_sec=churn_floor, variant=sql_variant
    )
    series_by_group = journal_repo.get_trade_series_by_setup_regime(
        db, since_ts, min_hold_sec=churn_floor, variant=sql_variant
    )

    # Aggregate across regimes for each setup_id.
    setup_series: dict[str, list[float]] = {}
    for (sid, _regime), series in series_by_group.items():
        if sid is None:
            continue
        setup_series.setdefault(sid, []).extend(series)

    result: dict[str, dict[str, float]] = {}
    setup_risk: dict[str, list[float]] = {}
    for row in rows:
        sid = row.get("setup_id")
        if not sid:
            continue
        rp = float(row.get("avg_risk_pct") or 0.0)
        setup_risk.setdefault(sid, []).append(rp)

    for sid, series in setup_series.items():
        vol = statistics.stdev(series) if len(series) >= 2 else 0.0
        risks = setup_risk.get(sid, [])
        avg_risk = sum(risks) / len(risks) if risks else 0.0
        result[sid] = {
            "volatility_R": vol,
            "risk_pct": avg_risk,
        }

    return result


def _empty(variant: str, as_of_ts: int) -> RiskContributionResponse:
    return RiskContributionResponse(
        rows=[],
        portfolio_var_usd=0.0,
        total_open_notional_usd=0.0,
        as_of_ts=as_of_ts,
        variant=variant,
    )
