"""HL terminal snapshot orchestrator.

`build_snapshot` is the composition root that the bootstrap / account / event-log /
SSE-stream routes share: it pulls market data (order_book), fills (fills), system
status (status), and manual orders (manual_orders), assembles the terminal-specific
sub-views (snapshot_views), and returns the typed HLSnapshotResponse.

The snapshot orchestration — including the price-derivation precedence
(REST mid > REST allMids > oracle_px > mark_px) and the conditional market-field
selection — is preserved verbatim from routes/hyperliquid.py. Pure view-shaping
builders live in snapshot_views.py; the two builders that touch Redis/services
(signal summary, terminal hints) stay here.

Dependencies (RedisOperations | None, HLRemoteInfo) are injected as parameters.
"""

from __future__ import annotations

import datetime
import json
from typing import Any

from fastapi import HTTPException

from allocator.config import AllocationConfig
from dashboard_api.hl_remote_info import HLRemoteInfo
from dashboard_api.models.hl_terminal_models import HLSnapshotResponse
from dashboard_api.services.hl import fills, order_book, positions, snapshot_views, status
from dashboard_api.services.hl._safe import safe_float, safe_int, safe_json
from dashboard_api.services.hl.manual_orders import list_orders
from dashboard_api.services.hl.readiness import (
    active_setups_for,
    derive_readiness_state,
    is_stub_confidence,
)
from dashboard_api.services.hl.status import HL_FEATURE_STALE_MS, HL_STALE_SIGNAL_AGE_SEC
from redis_layer.keys import hl_allocator_config, hl_risk_feedback, hl_signals, regime_current
from redis_layer.operations import RedisOperations

DEFAULT_TIMEFRAMES = ["1m", "5m", "15m", "1h"]


def ensure_symbol(symbol: str | None, symbols: list[str]) -> str:
    """Normalize + validate a requested symbol against the tracked set (404 if unknown)."""
    if not symbol:
        return symbols[0]
    normalized = symbol.upper()
    if normalized not in symbols:
        raise HTTPException(status_code=404, detail=f"Unsupported Hyperliquid symbol {normalized!r}")
    return normalized


def _load_risk_feedback(ops: RedisOperations | None, symbol: str) -> dict[str, Any]:
    """One-way Risk→TA feedback hash (hl:risk:feedback); {} on miss/error."""
    if ops is None:
        return {}
    try:
        return ops.hash_get(hl_risk_feedback(symbol)) or {}
    except Exception:
        return {}


def _read_regime(ops: RedisOperations | None, symbol: str) -> dict[str, Any]:
    """Real classifier regime (hl:regime:current); {} when absent/unparseable.

    Replaces the old ``adx_1m > 25`` hack: regime is a higher-timeframe structural
    concept owned by RegimeClassifierAgent (15m ADX / ATR-percentile), never a 1m
    derivation.
    """
    if ops is None:
        return {}
    try:
        return safe_json(ops.string_get(regime_current(symbol)))
    except Exception:
        return {}


def _active_setups(ops: RedisOperations | None, symbol: str) -> list[str]:
    """Allocator's explicitly-active setups for a symbol; [] on miss/floor/error."""
    if ops is None:
        return []
    try:
        alloc = AllocationConfig.from_json(ops.string_get(hl_allocator_config()))
    except Exception:
        return []
    return active_setups_for(alloc, symbol)


def _latest_signal(
    ops: RedisOperations | None,
    symbol: str,
    feature_snapshot: dict[str, Any],
    now_ms: int,
    has_position: bool,
    system_status: dict[str, Any],
) -> dict[str, Any]:
    entry = order_book.stream_entries(ops, hl_signals(symbol), count=1)
    fields = entry[0][1] if entry else {}
    updated_ts = feature_snapshot.get("updated_ts_ms")
    entry_conditions = _parse_entry_conditions(fields.get("entry_conditions"))
    metrics = status.load_monitoring_metrics(ops)
    risk_feedback = _load_risk_feedback(ops, symbol)
    regime = _read_regime(ops, symbol)
    active_setups = _active_setups(ops, symbol)
    confidence = safe_float(fields.get("confidence"))
    summary: dict[str, Any] = {
        "setupId": fields.get("setup_id"),
        "side": str(fields.get("side", "")).lower() if fields.get("side") else None,
        "confidence": confidence,
        "signalAgeSec": ((now_ms - int(fields.get("exchange_ts"))) / 1000.0) if fields and fields.get("exchange_ts") else None,
        "feedLatencyMs": (now_ms - int(updated_ts)) if updated_ts is not None else None,
        "riskState": "halted" if status.is_halted(ops, feature_snapshot, now_ms) else "ready",
        "executionStatus": "monitoring",
        "regime": str(regime.get("regime")) if regime.get("regime") else "unknown",
        "metrics": {
            "spreadBps": safe_float(feature_snapshot.get("spread_bps")),
            "l2Imbalance": safe_float(feature_snapshot.get("l2_imbalance")),
            "riskUtilizationPct": status.derive_risk_utilization(metrics),
            "executionQueue": 0,
        },
        "lastRejectReason": risk_feedback.get("reason"),
        "lastRejectConfidence": safe_float(risk_feedback.get("confidence")),
        "lastRejectTsMs": int(risk_feedback["ts_ms"]) if risk_feedback.get("ts_ms") else None,
        "entryConditions": entry_conditions,
    }
    summary["activeSetups"] = active_setups
    summary["regimeConfidence"] = safe_float(regime.get("confidence"))
    summary["confidenceIsStub"] = is_stub_confidence(confidence)
    summary["readinessState"] = derive_readiness_state(
        system_status=system_status,
        has_position=has_position,
        regime=regime,
        active_setups=active_setups,
        signal=summary,
        now_ms=now_ms,
        stale_age_sec=HL_STALE_SIGNAL_AGE_SEC,
    )
    return summary


def _parse_entry_conditions(raw: str | None) -> list[dict[str, Any]] | None:
    """Parse the hl:signals ``entry_conditions`` JSON field (M2.3).

    Returns None when the field is absent (back-compat: a signal that emitted no
    conditions), or [] when the field is present but unparseable (fail-safe — the
    snapshot route never 500s on a malformed producer payload).
    """
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _terminal_hints(
    symbol: str,
    trades: list[dict[str, Any]],
    signals: dict[str, Any],
    metrics: dict[str, str],
    fill_counts: dict[str, int],
) -> list[dict[str, Any]]:
    hints: list[dict[str, Any]] = []
    fills_total = safe_int(metrics.get("fills_total")) or 0
    if fills_total > 0 and not trades:
        others = {s: c for s, c in fill_counts.items() if s and s != symbol and c > 0}
        if others:
            syms = sorted(others.keys())
            hints.append(
                {
                    "kind": "fills_on_other_symbols",
                    "symbols": syms,
                    "counts": others,
                    "message": (
                        f"Paper fills are logged for {', '.join(syms)} — switch symbol above to view "
                        "position and chart markers."
                    ),
                }
            )
    feed_ms = signals.get("feedLatencyMs")
    if feed_ms is not None and float(feed_ms) > float(HL_FEATURE_STALE_MS):
        hints.append(
            {
                "kind": "stale_features",
                "feedLatencyMs": int(float(feed_ms)),
                "message": (
                    f"HL feature snapshot is about {float(feed_ms) / 1000.0:.0f}s stale — confirm run_hl.py "
                    "is running and the pipeline WebSocket is connected."
                ),
            }
        )

    age = signals.get("signalAgeSec")
    if age is not None and float(age) > HL_STALE_SIGNAL_AGE_SEC:
        feed_f = float(feed_ms) if feed_ms is not None else None
        features_fresh = feed_f is not None and feed_f <= float(HL_FEATURE_STALE_MS)
        if features_fresh:
            msg = (
                f"Last strategy signal is about {float(age):.0f}s old (hl:signals). "
                "If no setup fired, that is normal while the feature feed still updates."
            )
        else:
            msg = (
                f"Last strategy signal is about {float(age):.0f}s old — confirm run_hl.py is running with "
                "TA/strategies and hl:features is updating."
            )
        hints.append(
            {
                "kind": "stale_signal",
                "signalAgeSec": float(age),
                "message": msg,
            }
        )
    return hints


def build_snapshot(
    symbol: str,
    ops: RedisOperations | None,
    symbols: list[str],
    remote: HLRemoteInfo,
    now_ms: int,
) -> HLSnapshotResponse:
    """Assemble the full terminal snapshot for a symbol as a typed HLSnapshotResponse."""
    candles_1m = order_book.load_candles(symbol, "1m", 1440, ops, remote)
    feature_snapshot = status.latest_feature_snapshot(ops, symbol)
    system_status = status.build_system_status(ops, feature_snapshot, now_ms).model_dump()
    book = order_book.load_order_book(ops, symbol, remote)
    # Use REST-derived price so display matches exchange (e.g. app.hyperliquid.xyz).
    # Prefer: REST order book mid > REST allMids > oracle_px > mark_px (oracle correct when WS mark wrong).
    rest_mid: float | None = None
    if book.get("bids") and book.get("asks"):
        rest_mid = (book["bids"][0]["price"] + book["asks"][0]["price"]) / 2.0
    rest_mid_fallback = remote.fetch_mid(symbol) if rest_mid is None else None
    oracle_px = safe_float(feature_snapshot.get("oracle_px"))
    mark_px = safe_float(feature_snapshot.get("mark_px"))
    display_price = rest_mid if rest_mid is not None else rest_mid_fallback or oracle_px or mark_px
    trades, fill_counts = fills.scan_trade_logs(ops, symbol, limit=25)
    recent_trades = order_book.load_recent_trades(ops, symbol)
    open_position = positions.load_open_position(ops, symbol)
    position_meta = positions.load_position_meta(ops, open_position)
    position = snapshot_views.current_position(
        symbol, display_price or mark_px, open_position, now_ms,
        setup_id=position_meta.get("setupId"), confidence=position_meta.get("confidence"),
    )
    all_raw = positions.load_all_open_positions(ops)
    all_positions: dict[str, Any] = {}
    for sym, raw_rec in all_raw.items():
        if sym == symbol:
            if position is not None:
                all_positions[sym] = position
        else:
            sym_feat = status.latest_feature_snapshot(ops, sym)
            sym_mark = safe_float(sym_feat.get("oracle_px")) or safe_float(sym_feat.get("mark_px"))
            sym_meta = positions.load_position_meta(ops, raw_rec)
            shaped = snapshot_views.current_position(
                sym, sym_mark, raw_rec, now_ms,
                setup_id=sym_meta.get("setupId"), confidence=sym_meta.get("confidence"),
            )
            if shaped is not None:
                all_positions[sym] = shaped
    today = datetime.datetime.now(datetime.timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    day_start_ms = int(today.timestamp() * 1000)
    realized_pnl = fills.day_realized_pnl_usd(day_start_ms)
    signals = _latest_signal(
        ops, symbol, feature_snapshot, now_ms,
        has_position=position is not None, system_status=system_status,
    )
    metrics = status.load_monitoring_metrics(ops)
    terminal_hints = _terminal_hints(symbol, trades, signals, metrics, fill_counts)
    manual_orders = list_orders(symbol)
    open_orders = [order for order in manual_orders if order["status"] in {"open", "pending"}]
    event_log = snapshot_views.event_log(symbol, signals, trades, system_status, manual_orders)
    chart_markers = snapshot_views.chart_markers(trades, manual_orders)
    account = snapshot_views.account(symbol, position, system_status, trades, realized_pnl)
    return HLSnapshotResponse.model_validate(
        {
            "symbol": symbol,
            "symbols": list(symbols),
            "timeframes": list(DEFAULT_TIMEFRAMES),
            "topBar": snapshot_views.top_bar(symbol, feature_snapshot, candles_1m, system_status, display_price=display_price),
            "market": {
                "symbol": symbol,
                "lastPrice": display_price or (candles_1m[-1]["close"] if candles_1m else None),
                "spreadBps": book.get("spreadBps") if book.get("spread") is not None else safe_float(feature_snapshot.get("spread_bps")),
                "l2Imbalance": safe_float(feature_snapshot.get("l2_imbalance")),
                "vwap1m": display_price if display_price is not None else safe_float(feature_snapshot.get("vwap_1m")),
                "ema20": safe_float(feature_snapshot.get("ema20_1m")),
                "ema50": safe_float(feature_snapshot.get("ema21_1m")),
                "updatedTs": book.get("lastUpdated") if rest_mid is not None else safe_int(feature_snapshot.get("updated_ts_ms")),
            },
            "orderBook": book,
            "recentTrades": recent_trades,
            "signals": signals,
            "account": account,
            "position": position,
            "allPositions": all_positions,
            "openOrders": open_orders,
            "eventLog": event_log,
            "chartMarkers": chart_markers,
            "systemStatus": system_status,
            "terminalHints": terminal_hints,
        }
    )
