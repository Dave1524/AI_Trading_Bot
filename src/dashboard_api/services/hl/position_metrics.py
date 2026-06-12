"""Pure managed-position read + derive (Slice A read path).

Shapes the executor's published managed record (stop/target/r_distance/lifecycle/
opened_at/peak/trade_id/atr/mae_r/mfe_r/regime/time_stop) into the terminal's
managed wire fields. "Derive" means display distances only — never recompute the
engine's decisions.

Two reference frames, by design (mirrors the price-ladder wireframe):
- **R distances anchor at ENTRY** — the trade's risk frame. A protective stop reads
  ``-1R``, breakeven ``0R``, a trailing-in-profit stop a positive R.
- **% distances anchor at MARK** — immediate room from the live price to the level.

Signs follow the operator's PnL frame: a stop reads negative (downside), a target
positive (upside), for both LONG and SHORT.
"""

from __future__ import annotations

from typing import Any

from dashboard_api.services.hl._safe import safe_float


def managed_fields(
    record: dict[str, Any],
    *,
    direction: int,
    size: float,
    entry_price: float,
    mark: float,
    unrealized_pnl_usd: float,
    setup_id: str | None,
    confidence: float | None,
) -> dict[str, Any]:
    """Managed read + derived display fields merged into the position wire dict."""
    stop_px = safe_float(record.get("stop_px"))
    target_px = _positive_or_none(safe_float(record.get("target_px")))
    r_distance = safe_float(record.get("r_distance"))
    initial_risk_usd = (r_distance * size) if r_distance else None
    tp_targets_px = record.get("tp_targets_px") or []
    tp_fractions = record.get("tp_fractions") or []
    tranches_filled = int(record.get("tranches_filled") or 0)
    runner_fraction = safe_float(record.get("runner_fraction"))
    return {
        # Read straight off the published record.
        "stopPx": stop_px,
        "targetPx": target_px,
        "rDistance": r_distance,
        "lifecycle": record.get("lifecycle") or None,
        "openedAtMs": _as_int(record.get("opened_at_ms")),
        "peakMarkPx": safe_float(record.get("peak_mark_px")),
        "tradeId": record.get("trade_id") or None,
        "atrAtEntry": safe_float(record.get("atr_at_entry")),
        "maeR": safe_float(record.get("mae_r")),
        "mfeR": safe_float(record.get("mfe_r")),
        "regimeAtEntry": record.get("regime_at_entry") or None,
        "timeStopSec": safe_float(record.get("time_stop_sec")),
        "tpTargetsPx": [float(t) for t in tp_targets_px],
        "tpFractions": [float(f) for f in tp_fractions],
        "tranchesFilled": tranches_filled,
        "runnerFraction": runner_fraction,
        # Joined from the trade-log hash via trade_id.
        "setupId": setup_id,
        "confidence": confidence,
        # Derived display (distances only — not engine decisions).
        "initialRiskUsd": initial_risk_usd,
        "rMultiple": (unrealized_pnl_usd / initial_risk_usd) if initial_risk_usd else None,
        "stopDistancePct": _distance_pct(stop_px, mark, direction),
        "stopDistanceR": _distance_r(stop_px, entry_price, r_distance, direction),
        "targetDistancePct": _distance_pct(target_px, mark, direction),
        "targetDistanceR": _distance_r(target_px, entry_price, r_distance, direction),
        "trailActive": record.get("lifecycle") == "TRAILING",
        # Meaningless at 1x paper until leverage is modeled — render as "—".
        "liqPx": None,
    }


def _distance_pct(level: float | None, mark: float, direction: int) -> float | None:
    """Signed room from mark to level as a % of mark (PnL-frame: stop −, target +)."""
    if level is None or mark <= 0:
        return None
    return direction * (level - mark) / mark * 100.0


def _distance_r(
    level: float | None, entry_price: float, r_distance: float | None, direction: int
) -> float | None:
    """Signed distance from entry to level in R (stop ≈ −1R, target +; anchored at entry)."""
    if level is None or not r_distance:
        return None
    return direction * (level - entry_price) / r_distance


def _positive_or_none(value: float | None) -> float | None:
    """0.0 target means stop-only (no TP) — surface it as absent."""
    return value if value and value > 0 else None


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
