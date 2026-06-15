"""ATR + structure protective-stop engine (SPEC-009 S3, S3.1).

Pure, rule-based stop calculator. Computes a concrete price-level stop BEFORE
entry from the ATR already in the feature snapshot, with a regime-adaptive
multiplier ``k`` read from the regime classifier output.

NO Redis, NO ``contracts`` imports, NO runtime import of ``pre_trade.context``
(the context builder imports ``StopPlan`` from here under TYPE_CHECKING — the
dependency stays one-way). Callers read ``hl:features:{symbol}:latest`` and
``hl:regime:current:{symbol}`` and pass the parsed dicts in.

ATR-2N stop origin: Turtle rules (Covel, "Complete TurtleTrader", 2007). The
k=2.0 Turtle baseline is replaced by regime-adaptive k (S3.1). ``StreamingATR``
uses Wilder smoothing; the multiplier rationale holds regardless of smoothing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

# Canonical regime tokens emitted by RegimeClassifier (src/strategy/regime_classifier.py).
REGIME_TRENDING = "TRENDING"
REGIME_RANGE = "RANGE"
REGIME_VOLATILE = "VOLATILE"
REGIME_UNKNOWN = "unknown"

# Defaults mirror config/defaults.yaml -> hyperliquid.exits.stop_engine. [VERIFY] empirically.
_DEFAULT_K_TREND = 2.5
_DEFAULT_K_RANGE = 1.5
_DEFAULT_K_VOLATILE = 3.0
_DEFAULT_STRUCTURE_BUFFER_PCT = 0.001
_DEFAULT_ATR_KEY = "atr_1m"
# Minimum stop distance as a fraction of entry (10 bps). Floors the ATR distance so a
# warmup or too-fine ATR can't place the stop inside the noise band (Bug 3 / SPEC-009 S3).
_DEFAULT_MIN_ATR_PCT = 0.0010

_BASIS_ATR = "atr"
_BASIS_STRUCTURE = "structure"
_BASIS_HYBRID = "hybrid"


@dataclass
class StopPlan:
    """A concrete protective-stop plan computed before entry."""

    stop_px: float            # absolute price level of the stop
    stop_distance: float      # abs(entry_px - stop_px) in price units
    k_used: float             # ATR multiplier actually applied
    basis: str                # "atr" | "structure" | "hybrid"
    regime: str               # "TRENDING" | "RANGE" | "VOLATILE" | "unknown"
    reduce_size_signal: bool  # True when regime == VOLATILE -> Story 03/05 reduces size


def compute_stop_plan(
    entry_px: float,
    side: str,
    features: dict[str, Any],
    regime_json: dict[str, Any] | None,
    config: dict[str, Any],
) -> StopPlan | None:
    """Compute the protective stop plan.

    Returns None when ATR is unavailable (warmup) or entry_px <= 0, so the caller
    treats None as "cannot size/trade" and aborts (failure-safe, SPEC-009 S9).

    Regime-adaptive k (SPEC-009 S3.1):
      TRENDING -> k_atr_trend (wider, let winners run)
      RANGE    -> k_atr_range (tighter, quick admit-defeat)
      VOLATILE -> k_atr_volatile (wider + reduce_size_signal=True)
      unknown  -> k_atr_range (conservative fallback)
    """
    try:
        return _build_plan(entry_px, side, features, regime_json, config)
    except Exception:  # never raise into the trading path
        logger.exception("compute_stop_plan failed; returning None (failure-safe)")
        return None


def _build_plan(
    entry_px: float,
    side: str,
    features: dict[str, Any],
    regime_json: dict[str, Any] | None,
    config: dict[str, Any],
) -> StopPlan | None:
    if entry_px <= 0:
        return None
    atr = _read_atr(features, config)
    if atr is None:
        return None

    regime = _resolve_regime(regime_json)
    k = _select_k(regime, config)
    atr_distance = _floor_atr_distance(k * atr, entry_px, config)
    atr_stop_px = _atr_stop_px(entry_px, side, atr_distance)

    basis, stop_px, stop_distance = _apply_structure_override(
        entry_px, side, atr_stop_px, atr_distance, features, config
    )
    return StopPlan(
        stop_px=stop_px,
        stop_distance=stop_distance,
        k_used=k,
        basis=basis,
        regime=regime,
        reduce_size_signal=(regime == REGIME_VOLATILE),
    )


def _read_atr(features: dict[str, Any], config: dict[str, Any]) -> float | None:
    """Read the ATR from the feature snapshot; None on warmup (missing/None/<=0)."""
    atr_key = str(config.get("atr_key", _DEFAULT_ATR_KEY))
    raw = features.get(atr_key)
    if raw is None:
        return None
    atr = float(raw)
    return atr if atr > 0 else None


def min_stop_distance(entry_px: float, config: dict[str, Any]) -> float:
    """The ``min_atr_pct`` floor as an absolute distance (Bug 3, SPEC-009 S3).

    Public because the same floor gates strategy stop HINTS (M1,
    ``exits.trade_intent_hints``): a hint tighter than this would size LARGER
    via stop-derived sizing — the one direction that loosens risk.
    """
    min_pct = float(config.get("min_atr_pct", _DEFAULT_MIN_ATR_PCT))
    return entry_px * min_pct


def _floor_atr_distance(raw_distance: float, entry_px: float, config: dict[str, Any]) -> float:
    """Floor the ATR stop distance at ``min_atr_pct`` of entry (Bug 3, SPEC-009 S3).

    On warmup or with a too-fine ATR (live ``atr_1m`` ~0.18 pt), ``k*atr`` can land a
    fraction of a point from entry — inside the spread — and get hit by tick noise
    before the trade develops. The floor guarantees a minimum distance regardless of
    which ATR the config selects. The ``atr<=0`` warmup guard stays in ``_read_atr``,
    so this never resurrects a no-plan case into a trade.
    """
    return max(raw_distance, min_stop_distance(entry_px, config))


def _resolve_regime(regime_json: dict[str, Any] | None) -> str:
    """Map the regime key payload to a canonical token; unknown when missing/stale."""
    if not regime_json:
        return REGIME_UNKNOWN
    raw = regime_json.get("regime")
    if not isinstance(raw, str):
        return REGIME_UNKNOWN
    token = raw.strip().upper()
    if "TREND" in token:
        return REGIME_TRENDING
    if "VOLATIL" in token:
        return REGIME_VOLATILE
    if "RANG" in token:
        return REGIME_RANGE
    return REGIME_UNKNOWN


def _select_k(regime: str, config: dict[str, Any]) -> float:
    if regime == REGIME_TRENDING:
        return float(config.get("k_atr_trend", _DEFAULT_K_TREND))
    if regime == REGIME_VOLATILE:
        return float(config.get("k_atr_volatile", _DEFAULT_K_VOLATILE))
    return float(config.get("k_atr_range", _DEFAULT_K_RANGE))  # RANGE + unknown


def _is_long(side: str) -> bool:
    return side.upper() == "LONG"


def _atr_stop_px(entry_px: float, side: str, distance: float) -> float:
    return entry_px - distance if _is_long(side) else entry_px + distance


def _apply_structure_override(
    entry_px: float,
    side: str,
    atr_stop_px: float,
    atr_distance: float,
    features: dict[str, Any],
    config: dict[str, Any],
) -> tuple[str, float, float]:
    """Prefer a structure stop when it sits tighter than the ATR stop.

    No structure level (key_level <= 0) -> pure ATR. Structure inside the ATR
    band -> place the stop buffer_pct beyond key_level. Structure wider than the
    ATR stop -> keep the ATR stop but mark the basis hybrid (structure noted).
    """
    key_level = float(features.get("key_level") or 0.0)
    if key_level <= 0:
        return _BASIS_ATR, atr_stop_px, atr_distance

    buffer_pct = float(config.get("structure_buffer_pct", _DEFAULT_STRUCTURE_BUFFER_PCT))
    structure_px = _structure_stop_px(key_level, side, buffer_pct)
    structure_distance = abs(entry_px - structure_px)
    if structure_distance < atr_distance:
        return _BASIS_STRUCTURE, structure_px, structure_distance
    return _BASIS_HYBRID, atr_stop_px, atr_distance


def _structure_stop_px(key_level: float, side: str, buffer_pct: float) -> float:
    """Place the stop buffer_pct beyond key_level in the loss direction."""
    return key_level * (1 - buffer_pct) if _is_long(side) else key_level * (1 + buffer_pct)
