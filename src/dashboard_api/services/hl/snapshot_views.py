"""Pure terminal-snapshot view builders — shape already-fetched data into wire dicts.

These functions take data the terminal orchestrator has already gathered (trades,
signals, system status, manual orders, candles, feature snapshot) and assemble the
position / top-bar / event-log / chart-marker / account sub-views. They perform no
I/O — keeping terminal.py focused on orchestration and these on presentation.

Logic is preserved verbatim from routes/hyperliquid.py.
"""

from __future__ import annotations

import time
from typing import Any

from dashboard_api.services.hl import position_metrics
from dashboard_api.services.hl._safe import safe_float
from domain.decision_vocabulary import (
    EventLevel,
    REASONS,
    ReasonCode,
    reason_code_for_exit,
)


def current_position(
    symbol: str,
    mark_price: float | None,
    position_record: dict[str, Any] | None,
    now_ms: int,
    setup_id: str | None = None,
    confidence: float | None = None,
) -> dict[str, Any] | None:
    """Shape the executor's managed open-position record into the wire position view.

    ``position_record`` is the authoritative entry from ``hl:executor:positions``;
    None / missing core fields ⇒ flat (no position). ``setup_id`` / ``confidence`` are
    joined from the trade-log hash by the orchestrator (the builder stays pure). The
    managed fields the executor now publishes (stop/target/r_distance/lifecycle/…) are
    read + turned into display distances; a legacy record without them still validates.
    """
    if not position_record:
        return None
    entry_price = safe_float(position_record.get("entry_px"))
    size = safe_float(position_record.get("size"))
    side = str(position_record.get("side", "")).lower()
    if not entry_price or size is None or not side:
        return None
    direction = 1 if side in {"buy", "long"} else -1
    mark = mark_price if mark_price is not None else entry_price
    unrealized = (mark - entry_price) * size * direction
    notional = abs(mark * size)
    leverage = 1.0
    margin_used = notional / leverage if leverage else notional
    pnl_pct = ((mark - entry_price) / entry_price) * 100.0 * direction
    return {
        "symbol": symbol,
        "side": "long" if direction > 0 else "short",
        "size": size,
        "entryPrice": entry_price,
        "markPrice": mark,
        "unrealizedPnlUsd": unrealized,
        "unrealizedPnlPct": pnl_pct,
        "marginUsedUsd": margin_used,
        "leverage": leverage,
        "lastUpdated": now_ms,
        "source": "hl_executor_positions",
        **position_metrics.managed_fields(
            position_record,
            direction=direction,
            size=size,
            entry_price=entry_price,
            mark=mark,
            unrealized_pnl_usd=unrealized,
            setup_id=setup_id,
            confidence=confidence,
        ),
    }


def top_bar(
    symbol: str,
    feature_snapshot: dict[str, Any],
    candles_1m: list[dict[str, Any]],
    system_status: dict[str, Any],
    display_price: float | None = None,
) -> dict[str, Any]:
    price = display_price if display_price is not None else safe_float(feature_snapshot.get("mark_px"))
    if price is None and candles_1m:
        price = candles_1m[-1]["close"]
    high_24h = max((candle["high"] for candle in candles_1m), default=None)
    low_24h = min((candle["low"] for candle in candles_1m), default=None)
    volume_24h = sum(candle["volume"] for candle in candles_1m)
    open_24h = candles_1m[0]["open"] if candles_1m else None
    change_pct = ((price - open_24h) / open_24h * 100.0) if price is not None and open_24h else None
    change_usd = (price - open_24h) if price is not None and open_24h else None
    return {
        "symbol": symbol,
        "price": price,
        "oraclePrice": safe_float(feature_snapshot.get("oracle_px")),
        "change24hPct": change_pct,
        "change24hUsd": change_usd,
        "high24h": high_24h,
        "low24h": low_24h,
        "volume24h": volume_24h or None,
        "openInterest": safe_float(feature_snapshot.get("open_interest")),
        "fundingRate": safe_float(feature_snapshot.get("funding_rate")),
        "mode": "paper",
        "automationStatus": system_status["automationStatus"],
    }


def _entry_event(trade: dict[str, Any], symbol: str) -> dict[str, Any]:
    """One entry-fill event per scanned trade (replaces the old ``fill`` kind)."""
    meta = REASONS[ReasonCode.ENTRY_SIGNAL_FILL]
    return {
        "id": trade["tradeId"],
        "timestamp": trade["timestamp"],
        "symbol": symbol,
        "kind": meta.kind.value,
        "level": meta.level.value,
        "title": f"{trade['side'].upper()} {meta.title}",
        "detail": f"{trade['size']:.4f} @ {trade['fillPrice']:.2f}",
        "status": trade.get("setupId"),
        "reasonCode": ReasonCode.ENTRY_SIGNAL_FILL.value,
    }


def _exit_event(trade: dict[str, Any], symbol: str) -> dict[str, Any] | None:
    """One exit event per closed trade — omitted for open trades / unknown reasons."""
    code = reason_code_for_exit(trade.get("exitReason") or "")
    if code is None:
        return None
    meta = REASONS[code]
    return {
        "id": f"exit-{trade['tradeId']}",
        "timestamp": trade.get("exitTs") or trade["timestamp"],
        "symbol": symbol,
        "kind": meta.kind.value,
        "level": meta.level.value,
        "title": f"{trade['side'].upper()} {meta.title}",
        "detail": _exit_detail(trade),
        "status": trade.get("lifecycleState"),
        "reasonCode": code.value,
    }


def _exit_detail(trade: dict[str, Any]) -> str:
    parts: list[str] = []
    realized_r = trade.get("realizedR")
    if realized_r is not None:
        parts.append(f"{realized_r:+.2f}R")
    size, exit_px = trade.get("size"), trade.get("exitPx")
    if size is not None and exit_px is not None:
        parts.append(f"{size:.4f} @ {exit_px:.2f}")
    detail = " · ".join(parts)
    flatten_reason = trade.get("flattenReason")
    if flatten_reason:
        return f"{detail} ({flatten_reason})" if detail else f"({flatten_reason})"
    return detail


def _partial_exit_event(trade: dict[str, Any], symbol: str) -> dict[str, Any] | None:
    """One partial-close event when the trade carries a manual partial-exit fact.

    The trade-log hash stores only the LAST partial (last-wins fields), so at most
    one partial event shows per trade — acceptable for the v1 write path.
    """
    ts = trade.get("partialExitTs")
    if ts is None:
        return None
    meta = REASONS[ReasonCode.EXIT_MANUAL]
    return {
        "id": f"pexit-{trade['tradeId']}-{ts}",
        "timestamp": ts,
        "symbol": symbol,
        "kind": meta.kind.value,
        "level": meta.level.value,
        "title": f"{trade['side'].upper()} partial close",
        "detail": _partial_exit_detail(trade),
        "status": trade.get("lifecycleState"),
        "reasonCode": ReasonCode.EXIT_MANUAL.value,
    }


def _partial_exit_detail(trade: dict[str, Any]) -> str:
    parts: list[str] = []
    pct = trade.get("partialExitPct")
    if pct is not None:
        parts.append(f"{pct:.0%}")
    realized_r = trade.get("partialRealizedR")
    if realized_r is not None:
        parts.append(f"{realized_r:+.2f}R")
    size, px = trade.get("partialExitSize"), trade.get("partialExitPx")
    if size is not None and px is not None:
        parts.append(f"{size:.4f} @ {px:.2f}")
    return " · ".join(parts)


def event_log(
    symbol: str,
    signals: dict[str, Any],
    trades: list[dict[str, Any]],
    system_status: dict[str, Any],
    manual_orders: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    if signals.get("setupId"):
        events.append(
            {
                "id": f"signal-{symbol}-{signals['setupId']}",
                "timestamp": int(time.time() * 1000) - int((signals.get("signalAgeSec") or 0) * 1000),
                "symbol": symbol,
                "kind": "signal",
                "level": "info",
                "title": f"{signals.get('side', 'neutral').upper()} signal",
                "detail": signals.get("setupId"),
                "status": signals.get("riskState"),
            }
        )
    seen_partial_exits: set[tuple] = set()
    for trade in trades[:8]:
        events.append(_entry_event(trade, symbol))
        exit_event = _exit_event(trade, symbol)
        if exit_event is not None:
            events.append(exit_event)
        partial_event = _partial_exit_event(trade, symbol)
        if partial_event is not None:
            dedup_key = (partial_event["timestamp"], trade.get("partialExitPx"), trade.get("partialExitPct"))
            if dedup_key not in seen_partial_exits:
                seen_partial_exits.add(dedup_key)
                events.append(partial_event)
    for order in manual_orders[:8]:
        events.append(
            {
                "id": order["orderId"],
                "timestamp": order["updatedAt"],
                "symbol": symbol,
                "kind": "order",
                "level": "warn" if order["status"] == "rejected" else "info",
                "title": f"{order['side'].upper()} {order['orderType']}",
                "detail": f"{order['size']:.4f} {order['symbol']}",
                "status": order["status"],
            }
        )
    if system_status["warning"]:
        events.append(
            {
                "id": f"system-{symbol}",
                "timestamp": int(time.time() * 1000),
                "symbol": symbol,
                "kind": "system",
                "level": "error",
                "title": "System halt",
                "detail": system_status["warning"],
                "status": system_status["automationStatus"],
            }
        )
    events.sort(key=lambda item: item["timestamp"], reverse=True)
    return events[:20]


def _marker_color(level: EventLevel) -> str:
    if level == EventLevel.SUCCESS:
        return "#00c853"
    if level in (EventLevel.WARN, EventLevel.ERROR):
        return "#ff5252"
    return "#3b82f6"


def _exit_marker(trade: dict[str, Any]) -> dict[str, Any] | None:
    """Chart marker for a closed trade at its exit price/time (None if still open)."""
    code = reason_code_for_exit(trade.get("exitReason") or "")
    exit_ts, exit_px = trade.get("exitTs"), trade.get("exitPx")
    if code is None or exit_ts is None or exit_px is None:
        return None
    meta = REASONS[code]
    return {
        "id": f"exit-{trade['tradeId']}",
        "time": exit_ts,
        "label": meta.title,
        "text": f"{trade['size']:.4f} @ {exit_px:.2f}",
        "color": _marker_color(meta.level),
    }


def chart_markers(
    trades: list[dict[str, Any]], manual_orders: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    markers: list[dict[str, Any]] = []
    for trade in trades[:10]:
        markers.append(
            {
                "id": trade["tradeId"],
                "time": trade["timestamp"],
                "label": trade["side"].upper(),
                "text": f"{trade['size']:.4f} @ {trade['fillPrice']:.2f}",
                "color": "#00c853" if trade["side"] in {"buy", "long"} else "#ff5252",
            }
        )
        exit_marker = _exit_marker(trade)
        if exit_marker is not None:
            markers.append(exit_marker)
    for order in manual_orders[:20]:
        if order["status"] != "filled":
            continue
        markers.append(
            {
                "id": order["orderId"],
                "time": order["updatedAt"],
                "label": f"M-{order['side'].upper()}",
                "text": f"{order['size']:.4f} @ {order['executedPrice']:.2f}",
                "color": "#3b82f6",
            }
        )
    markers.sort(key=lambda item: item["time"])
    return markers


def account(
    symbol: str,
    position: dict[str, Any] | None,
    system_status: dict[str, Any],
    trades: list[dict[str, Any]],
    realized_pnl: float = 0.0,
) -> dict[str, Any]:
    equity = 10_000.0 + realized_pnl
    realized = realized_pnl
    if position is not None:
        equity += position["unrealizedPnlUsd"]
    margin_used = position["marginUsedUsd"] if position else 0.0
    return {
        "symbol": symbol,
        "paperMode": system_status["paperMode"],
        "liveModeEnabled": system_status["liveModeEnabled"],
        "equityUsd": equity,
        "availableUsd": equity - margin_used,
        "marginUsedUsd": margin_used,
        "unrealizedPnlUsd": position["unrealizedPnlUsd"] if position else 0.0,
        "realizedPnlUsd": realized,
        "openPositionCount": 1 if position else 0,
        "killSwitchActive": system_status["killSwitchActive"],
        "automationStatus": system_status["automationStatus"],
    }
