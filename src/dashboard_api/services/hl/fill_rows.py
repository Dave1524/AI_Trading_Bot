"""Redis hl:trade_log hash -> HLFillRow normalization.

Maps the paper trade-log hashes (written by the HL executor) into the row dicts the
fills service merges with SQLite. Kept separate from fills.py so the merge/rollup
aggregation stays focused. Logic preserved verbatim from routes/hyperliquid.py.
"""

from __future__ import annotations

from typing import Any

from dashboard_api.services.hl._safe import safe_float, safe_int
from redis_layer.operations import RedisOperations


def filled_ts_to_ms(raw: Any) -> int:
    """Coerce a filled_ts (seconds or ms) into integer milliseconds; 0 if unparseable."""
    if raw is None or raw == "":
        return 0
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0
    if v < 1e12:
        return int(v * 1000)
    return int(v)


def redis_hash_to_fill_row(key: str, data: dict[str, Any]) -> dict[str, Any] | None:
    """One hl:trade_log:* hash -> HLFillRow dict, or None when required fields are missing."""
    trade_id = (data.get("trade_id") or "").strip() or key.removeprefix("hl:trade_log:")
    sym = (data.get("symbol") or "").strip()
    fill_px = safe_float(data.get("fill_px"))
    size = safe_float(data.get("size"))
    if not trade_id or not sym or fill_px is None or size is None:
        return None
    conf = safe_float(data.get("confidence"))
    if conf is None:
        conf = 0.0
    slip = safe_float(data.get("slippage_bps"))
    if slip is None:
        slip = 0.0
    ex_ts = safe_int(data.get("exchange_ts"))
    if ex_ts is None:
        ex_ts = 0
    cap = safe_float(data.get("capital_usd"))
    if cap is None:
        cap = 0.0
    fts_raw = data.get("filled_ts")
    ts = filled_ts_to_ms(fts_raw)
    try:
        fts_f = float(fts_raw) if fts_raw not in (None, "") else 0.0
    except (TypeError, ValueError):
        fts_f = 0.0
    created_at = fts_f if fts_f and fts_f < 1e12 else (ts / 1000.0)
    return {
        "id": None,
        "trade_id": trade_id,
        "ts": ts,
        "symbol": sym,
        "side": str(data.get("side") or "").upper(),
        "size": float(size),
        "fill_px": float(fill_px),
        "slippage_bps": float(slip),
        "setup_id": str(data.get("setup_id") or ""),
        "confidence": float(conf),
        "exchange_ts": int(ex_ts),
        "capital_usd": float(cap),
        "pnl_usd": safe_float(data.get("pnl_usd")),
        "gross_pnl_usd": safe_float(data.get("gross_pnl_usd")),
        "fee_usd": safe_float(data.get("fee_usd")),
        "builder_fee_usd": safe_float(data.get("builder_fee_usd")),
        "funding_usd": safe_float(data.get("funding_usd")),
        "net_pnl_usd": safe_float(data.get("net_pnl_usd")),
        "accounting_source": data.get("accounting_source"),
        "fee_token": data.get("fee_token"),
        "exchange_tid": data.get("exchange_tid"),
        "exchange_oid": data.get("exchange_oid"),
        "exchange_hash": data.get("exchange_hash"),
        "crossed": safe_int(data.get("crossed")),
        "liquidity_role": data.get("liquidity_role"),
        "raw_payload_json": data.get("raw_payload_json"),
        "created_at": float(created_at),
        "pre_trade_context": data.get("pre_trade_context"),
        "pre_trade_score": safe_float(data.get("pre_trade_score")),
        "pre_trade_blocked": int(data.get("pre_trade_blocked") or 0),
        "pre_trade_block_reason": data.get("pre_trade_block_reason"),
    }


def fill_rows_from_redis(ops: RedisOperations | None) -> list[dict[str, Any]]:
    """Scan hl:trade_log:* and return all parseable fill rows ([] on any failure)."""
    if ops is None:
        return []
    try:
        keys = ops.keys_scan("hl:trade_log:*", count=2000, page_size=200)
    except Exception:
        return []
    rows: list[dict[str, Any]] = []
    for key in keys:
        data = ops.hash_get(key)
        if not data:
            continue
        row = redis_hash_to_fill_row(key, data)
        if row is not None:
            rows.append(row)
    return rows
