"""HL-PR-09: Stop-distance position sizing for Hyperliquid perps."""

import logging
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class Signal(Protocol):
    """Minimal signal interface required for position sizing."""

    price: float


def compute_size(
    signal: Signal,
    capital_usd: float,
    atr: float | None,
    config: dict,
) -> float:
    """DEPRECATED: use ``compute_size_from_stop``. ATR-proxy fallback only.

    Sizes from ``k_atr * atr`` as a STAND-IN for the real stop distance. New HL
    paths must size from ``StopPlan.stop_distance`` via ``compute_size_from_stop``
    (SPEC-009 S4); this is kept intact for backward compatibility and as the
    fallback when no ``StopPlan`` is available yet (warmup / pre-Story-02 wiring).

    Formula: raw_size = (risk_pct * capital_usd) / (k_atr * atr * signal.price)
    Capped at: capital_usd * max_position_pct

    Returns 0.0 if ATR is None, <= 0, or signal.price <= 0, or on any error.

    Config keys (all optional):
        risk_pct (default 0.01) — fraction of capital to risk per trade
        k_atr    (default 2.0)  — ATR multiplier for stop distance
        max_position_pct (default 0.05) — hard cap as fraction of capital
    """
    try:
        if atr is None or atr <= 0:
            return 0.0
        if signal.price <= 0:
            return 0.0

        risk_pct: float = float(config.get("risk_pct", 0.01))
        k_atr: float = float(config.get("k_atr", 2.0))
        max_position_pct: float = float(config.get("max_position_pct", 0.05))

        raw_size = (risk_pct * capital_usd) / (k_atr * atr * signal.price)
        cap = capital_usd * max_position_pct
        return min(raw_size, cap)
    except Exception:
        logger.warning("compute_size: unexpected error; returning 0.0", exc_info=True)
        return 0.0


# Documented in-calculator defaults (SPEC-009 S4, S13). Used when the config dict
# is missing a key so a missing/partial dict never crashes the trading path.
_DEFAULT_RISK_PER_TRADE_PCT = 0.005
_DEFAULT_MAX_POSITION_PCT = 0.003
_DEFAULT_KELLY_FRACTION = 0.25
_VOLATILE_RISK_MULTIPLIER = 0.5


def compute_size_from_stop(
    signal: Signal,
    capital_usd: float,
    stop_distance: float | None,
    config: dict,
) -> float:
    """Size from the REAL stop distance (SPEC-009 S4, epic principle #1).

    ``stop_distance`` is the ABSOLUTE price gap per unit (``StopPlan.stop_distance``),
    NOT a fraction. The stop defines the trade and the size (Tharp 1998; Turtle).

        raw_size   = (capital_usd * effective_risk_pct) / stop_distance
        cap_size   = (capital_usd * max_position_pct)   / signal.price
        size_units = min(raw_size, cap_size)                       # then Kelly cap

    VOLATILE regime halves risk BEFORE the cap when ``config["reduce_size"]`` is
    True (driven by ``StopPlan.reduce_size_signal``). Fractional Kelly (S4.3) is a
    CEILING only and never raises size above the fixed-fractional result; it stays
    disabled until win/loss history exists.

    Returns 0.0 on warmup (``stop_distance`` None/<=0), bad price/capital, or any
    error (failure-safe, SPEC-009 S9).

    NOTIONAL cap (S4.1): ``max_leverage`` (per-trade notional as a MULTIPLE of
    capital, e.g. 3.0 = 3x — the HL Phase-0 leverage cap) takes precedence when
    present and > 0; otherwise ``max_position_pct`` (a fraction of capital, e.g.
    0.003) is used. The math is identical (``cap_size = capital * X / price``);
    only the semantic differs — HL passes a leverage multiple, Polymarket/Kelly a
    fraction. A tighter stop hits the leverage cap (less risk); a wider stop lets
    the fixed-fractional risk bind.

    Config keys (all optional, with defaults):
        risk_per_trade_pct        (0.005)  fraction of capital risked per trade
        max_leverage              (none)   NOTIONAL cap as a MULTIPLE of capital; wins over max_position_pct
        max_position_pct          (0.003)  NOTIONAL cap as fraction of capital (fallback)
        reduce_size               (False)  halve risk for VOLATILE regime
        fractional_kelly_enabled  (False)  apply the Kelly cap
        fractional_kelly_fraction (0.25)   Kelly multiplier (0.25-0.5)
        kelly_win_rate            (None)   historical win rate (0-1); None disables
        kelly_avg_win_r           (None)   avg win in R-multiples; None disables
        kelly_avg_loss_r          (None)   avg loss in R-multiples (>0); None disables
    """
    try:
        return _size_from_stop(signal, capital_usd, stop_distance, config)
    except Exception:
        logger.warning("compute_size_from_stop: unexpected error; returning 0.0", exc_info=True)
        return 0.0


def _size_from_stop(
    signal: Signal,
    capital_usd: float,
    stop_distance: float | None,
    config: dict,
) -> float:
    entry_px = signal.price
    if not _inputs_valid(capital_usd, stop_distance, entry_px):
        return 0.0

    effective_risk_pct = _effective_risk_pct(config)
    raw_size = (capital_usd * effective_risk_pct) / stop_distance
    cap_size = (capital_usd * _notional_cap_pct(config)) / entry_px
    size = min(raw_size, cap_size)
    return _apply_kelly_cap(size, capital_usd, entry_px, config)


def _inputs_valid(capital_usd: float, stop_distance: float | None, entry_px: float) -> bool:
    if stop_distance is None or stop_distance <= 0:
        logger.debug("compute_size_from_stop: stop_distance warmup/invalid; size 0.0")
        return False
    return capital_usd > 0 and entry_px > 0


def _effective_risk_pct(config: dict) -> float:
    """Fixed-fractional risk, halved for VOLATILE regime (applied before the cap)."""
    risk_pct = float(config.get("risk_per_trade_pct", _DEFAULT_RISK_PER_TRADE_PCT))
    if config.get("reduce_size"):
        return risk_pct * _VOLATILE_RISK_MULTIPLIER
    return risk_pct


def _notional_cap_pct(config: dict) -> float:
    """Notional cap as a fraction/multiple of capital.

    ``max_leverage`` (HL Phase 0: per-trade notional as a MULTIPLE of capital, e.g.
    3.0 = 3x) wins when present and > 0; otherwise the legacy ``max_position_pct``
    fraction (default 0.003) governs, so Polymarket/Kelly callers are unchanged.
    """
    lev = config.get("max_leverage")
    if lev is not None:
        try:
            lev_f = float(lev)
        except (TypeError, ValueError):
            lev_f = 0.0
        if lev_f > 0:
            return lev_f
    return float(config.get("max_position_pct", _DEFAULT_MAX_POSITION_PCT))


def _apply_kelly_cap(size: float, capital_usd: float, entry_px: float, config: dict) -> float:
    """Cap-only fractional Kelly (S4.3): never raises size above the fixed result."""
    if not config.get("fractional_kelly_enabled"):
        return size
    kelly_units = _kelly_units(capital_usd, entry_px, config)
    if kelly_units is None:
        return size
    return min(size, kelly_units)


def _kelly_units(capital_usd: float, entry_px: float, config: dict) -> float | None:
    """Fractional-Kelly units, or None when history is missing/inconsistent."""
    p = config.get("kelly_win_rate")
    avg_win_r = config.get("kelly_avg_win_r")
    avg_loss_r = config.get("kelly_avg_loss_r")
    if p is None or avg_win_r is None or avg_loss_r is None or avg_loss_r <= 0:
        return None
    b = avg_win_r / avg_loss_r
    kelly_f = (b * p - (1 - p)) / b
    fraction = float(config.get("fractional_kelly_fraction", _DEFAULT_KELLY_FRACTION))
    units = (max(kelly_f, 0.0) * fraction * capital_usd) / entry_px
    return units
