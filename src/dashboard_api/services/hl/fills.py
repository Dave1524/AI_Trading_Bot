"""HL fills aggregation — merge SQLite (when present) with Redis paper trade logs.

The DB singleton is owned by dashboard_api.deps.get_hl_db; this module delegates
to it so both direct callers and Depends(get_hl_db) share the same instance and
tests can swap via app.dependency_overrides.  Union/merge and performance-rollup
logic remain here.  Redis hash → fill-row normalization lives in fill_rows.py.

`scan_trade_logs` is the single-SCAN terminal helper (trades for one symbol +
per-symbol fill counts) used by the terminal snapshot orchestrator.

Dependencies (RedisOperations | None) are injected as parameters.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from dashboard_api.models.hl_account_models import HLFillsResponse, HLFillsSummary
from dashboard_api.services.hl._safe import safe_float
from dashboard_api.services.hl.fill_rows import fill_rows_from_redis
from redis_layer.operations import RedisOperations
from storage import hl_fills_repo
from storage.database import DatabaseManager

def get_hl_db() -> DatabaseManager | None:
    """Return a DatabaseManager for the HL fills DB; returns None if unavailable.

    Delegates to dashboard_api.deps.get_hl_db (the canonical singleton) so that
    both direct callers and Depends(get_hl_db) share the same instance and tests
    can swap it via app.dependency_overrides[deps.get_hl_db].
    """
    from dashboard_api.deps import get_hl_db as _deps_get_hl_db

    return _deps_get_hl_db()


def _merge_hl_fill_rows(
    db_rows: list[dict[str, Any]],
    redis_rows: list[dict[str, Any]],
    since_ts: int | None,
    limit: int,
) -> list[dict[str, Any]]:
    """Union by trade_id; database row wins on conflict (authoritative when both exist)."""
    by_id: dict[str, dict[str, Any]] = {}
    for row in redis_rows:
        tid = row.get("trade_id")
        if isinstance(tid, str) and tid:
            by_id[tid] = row
    for row in db_rows:
        tid = row.get("trade_id")
        if isinstance(tid, str) and tid:
            by_id[tid] = row
    merged = list(by_id.values())
    if since_ts is not None:
        merged = [r for r in merged if int(r.get("ts") or 0) >= since_ts]
    merged.sort(key=lambda r: int(r.get("ts") or 0), reverse=True)
    return merged[:limit]


def _hl_performance_summary_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {
            "total_fills": 0,
            "avg_slippage_bps": None,
            "total_pnl_usd": None,
            "by_symbol": [],
            "by_setup": [],
        }
    slips = [float(r["slippage_bps"]) for r in rows if r.get("slippage_bps") is not None]
    avg_slip = sum(slips) / len(slips) if slips else None
    pnls = [float(r["pnl_usd"]) for r in rows if r.get("pnl_usd") is not None]
    total_pnl = sum(pnls) if pnls else None

    sym_acc: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"fills": 0, "slip_sum": 0.0, "slip_n": 0, "pnl_sum": 0.0, "pnl_n": 0}
    )
    setup_acc: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"fills": 0, "slip_sum": 0.0, "slip_n": 0, "pnl_sum": 0.0, "pnl_n": 0}
    )
    for r in rows:
        sym = str(r.get("symbol") or "?")
        su = str(r.get("setup_id") or "?")
        for _, bucket in ((sym, sym_acc[sym]), (su, setup_acc[su])):
            bucket["fills"] += 1
            sb = r.get("slippage_bps")
            if sb is not None:
                bucket["slip_sum"] += float(sb)
                bucket["slip_n"] += 1
            pu = r.get("pnl_usd")
            if pu is not None:
                bucket["pnl_sum"] += float(pu)
                bucket["pnl_n"] += 1

    def _rollup(acc: dict[str, dict[str, Any]], key_name: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for key, b in sorted(acc.items()):
            n = b["fills"]
            avg_s = (b["slip_sum"] / b["slip_n"]) if b["slip_n"] else None
            pnl_total = b["pnl_sum"] if b["pnl_n"] else None
            out.append(
                {
                    key_name: key,
                    "fills": n,
                    "avg_slip": avg_s,
                    "pnl": pnl_total,
                }
            )
        return out

    return {
        "total_fills": len(rows),
        "avg_slippage_bps": avg_slip,
        "total_pnl_usd": total_pnl,
        "by_symbol": _rollup(sym_acc, "symbol"),
        "by_setup": _rollup(setup_acc, "setup_id"),
    }


def scan_trade_logs(
    ops: RedisOperations | None, symbol: str, limit: int = 25
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Single SCAN of hl:trade_log:* — trades for symbol + per-symbol fill counts."""
    if ops is None:
        return [], {}
    try:
        keys = ops.keys_scan("hl:trade_log:*", count=500, page_size=200)
    except Exception:
        return [], {}
    trades: list[dict[str, Any]] = []
    fill_counts: dict[str, int] = {}
    for key in keys:
        data = ops.hash_get(key)
        if not data:
            continue
        sym = data.get("symbol")
        if sym:
            fill_counts[sym] = fill_counts.get(sym, 0) + 1
        if sym != symbol:
            continue
        timestamp = safe_float(data.get("filled_ts")) or (safe_float(data.get("exchange_ts")) or 0.0) / 1000.0
        fill_px = safe_float(data.get("fill_px"))
        size = safe_float(data.get("size"))
        if fill_px is None or size is None:
            continue
        exit_ts = safe_float(data.get("exit_ts"))
        partial_ts = safe_float(data.get("partial_exit_ts"))
        trades.append(
            {
                "tradeId": data.get("trade_id", key.removeprefix("hl:trade_log:")),
                "symbol": symbol,
                "side": str(data.get("side", "")).lower() or "buy",
                "size": size,
                "fillPrice": fill_px,
                "slippageBps": safe_float(data.get("slippage_bps")),
                "setupId": data.get("setup_id"),
                "confidence": safe_float(data.get("confidence")),
                "timestamp": int(timestamp * 1000),
                # Exit facts (present only on closed trades) — the event-log / chart
                # projection reads these off the trade dict, never the raw hash.
                "exitReason": data.get("exit_reason") or None,
                "lifecycleState": data.get("lifecycle_state") or None,
                "exitTs": int(exit_ts) if exit_ts is not None else None,
                "exitPx": safe_float(data.get("exit_px")),
                "realizedR": safe_float(data.get("realized_r")),
                "flattenReason": data.get("flatten_reason") or None,
                # Partial-exit fact (Slice C manual partial close) — last partial wins.
                "partialExitPct": safe_float(data.get("partial_exit_pct")),
                "partialExitSize": safe_float(data.get("partial_exit_size")),
                "partialExitPx": safe_float(data.get("partial_exit_px")),
                "partialExitTs": int(partial_ts) if partial_ts is not None else None,
                "partialRealizedR": safe_float(data.get("partial_realized_r")),
            }
        )
    trades.sort(key=lambda item: item["timestamp"], reverse=True)
    seen_fills: set[tuple] = set()
    unique_trades: list[dict[str, Any]] = []
    for t in trades:
        key = (t["symbol"], t["fillPrice"], round(t["size"], 8))
        if key not in seen_fills:
            seen_fills.add(key)
            unique_trades.append(t)
    trades = unique_trades
    return trades[:limit], fill_counts


def get_fills(
    ops: RedisOperations | None,
    since_ts: int | None,
    limit: int,
    db: DatabaseManager | None,
) -> HLFillsResponse:
    """Paginated HL fills: merges SQLite (when available) with Redis hl:trade_log:* (paper).

    The DB is injected (route uses Depends(get_hl_db)) so tests can null it via
    app.dependency_overrides; never re-fetch the singleton here.
    """
    db_rows: list[dict[str, Any]] = []
    if db is not None:
        try:
            db_rows = hl_fills_repo.get_hl_fills(db, since_ts=since_ts, limit=max(limit, 2000))
        except Exception:
            db_rows = []
    redis_rows = fill_rows_from_redis(ops) if ops else []
    try:
        rows = _merge_hl_fill_rows(db_rows, redis_rows, since_ts, limit)
    except Exception:
        rows = []
    return HLFillsResponse.model_validate(rows)


def get_fills_summary(
    ops: RedisOperations | None, since_ts: int | None, db: DatabaseManager | None
) -> HLFillsSummary:
    """Aggregate HL fill stats from merged DB + Redis hl:trade_log (matches terminal paper fills).

    The DB is injected (route uses Depends(get_hl_db)) so tests can null it via
    app.dependency_overrides; never re-fetch the singleton here.
    """
    db_rows: list[dict[str, Any]] = []
    if db is not None:
        try:
            db_rows = hl_fills_repo.get_hl_fills(db, since_ts=since_ts, limit=10_000)
        except Exception:
            db_rows = []
    redis_rows = fill_rows_from_redis(ops) if ops else []
    try:
        merged = _merge_hl_fill_rows(db_rows, redis_rows, since_ts, 10_000)
        summary = _hl_performance_summary_from_rows(merged)
    except Exception:
        summary = {
            "total_fills": 0,
            "avg_slippage_bps": None,
            "total_pnl_usd": None,
            "by_symbol": [],
            "by_setup": [],
        }
    return HLFillsSummary.model_validate(summary)


def day_realized_pnl_usd(day_start_ms: int) -> float:
    """Realized USD PnL for trades fully closed today (since day_start_ms).

    Returns 0.0 when the DB is unavailable or no matching trades exist.
    """
    db = get_hl_db()
    if db is None:
        return 0.0
    try:
        return hl_fills_repo.get_day_realized_pnl_usd(db, day_start_ms)
    except Exception:
        return 0.0
