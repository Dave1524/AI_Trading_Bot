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
_DEFAULT_STRUCTURE_ANCHOR = True
# Which published range level anchors the structural stop: "key" = the inner key
# level (range_key_lower for LONG / range_key_upper for SHORT, DoopieCash Level-2
# at the level the crowd parks at); "extreme" = the range edge (range_low /
# range_high).
_DEFAULT_STRUCTURE_LEVEL = "key"
_DEFAULT_ATR_KEY = "atr_1m"
# Minimum stop distance as a fraction of entry (10 bps). Floors the ATR distance so a
# warmup or too-fine ATR can't place the stop inside the noise band (Bug 3 / SPEC-009 S3).
_DEFAULT_MIN_ATR_PCT = 0.0010
# Cost floor multiple: no protective stop may be tighter than this multiple of the true
# round-trip cost, so per-trade fee drag stays <= 1/mult of R. 0.0 = disabled (the live
# default until a config sets it), which keeps the bare-ATR floor byte-identical.
_DEFAULT_MIN_STOP_COST_MULT = 0.0
# True round-trip cost in bps. Reuses the edge-vs-cost gate's knob name so the stop floor
# and the entry gate read the SAME cost number (no second cost that can drift).
_DEFAULT_ROUND_TRIP_BPS = 12.0
_BPS = 10_000.0

# Live runs feed 1m bars (no interval override). The backtest stamps ``bar_interval`` so
# the engine can overlay interval-appropriate stop params (e.g. a wider ``min_atr_pct``
# floor at 1d) — a 10 bps floor calibrated for 1m noise is absurdly tight on a daily bar.
_LIVE_BAR_INTERVAL = "1m"

_BASIS_ATR = "atr"
_BASIS_STRUCTURE = "structure"


@dataclass
class StopPlan:
    """A concrete protective-stop plan computed before entry."""

    stop_px: float            # absolute price level of the stop
    stop_distance: float      # abs(entry_px - stop_px) in price units
    k_used: float             # ATR multiplier actually applied
    basis: str                # "atr" | "structure" (Level-2 range structure)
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
    cfg = _resolve_interval_config(config)
    atr = _read_atr(features, cfg)
    if atr is None:
        return None

    regime = _resolve_regime(regime_json)
    k = _select_k(regime, cfg)
    atr_distance = _floor_atr_distance(k * atr, entry_px, cfg)
    atr_stop_px = _atr_stop_px(entry_px, side, atr_distance)

    basis, stop_px, stop_distance = _apply_structure_override(
        entry_px, side, atr_stop_px, atr_distance, features, cfg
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


def _resolve_interval_config(config: dict[str, Any]) -> dict[str, Any]:
    """Overlay the interval-specific stop params onto the base config.

    Live feeds 1m (or stamps no ``bar_interval``) → no override → the returned
    dict is the input unchanged, so the live stop path is byte-identical. The
    backtest stamps ``bar_interval`` + a ``stop_params_by_interval`` sub-dict;
    the matching entry is shallow-merged over the base reads (``k_atr_*``,
    ``min_atr_pct``, ``atr_key``). Fail-open: a missing/non-dict override or a
    1m/absent interval returns the base config verbatim.
    """
    interval = config.get("bar_interval")
    if not interval or str(interval) == _LIVE_BAR_INTERVAL:
        return config
    overrides = config.get("stop_params_by_interval")
    if not isinstance(overrides, dict):
        return config
    override = overrides.get(str(interval))
    if not isinstance(override, dict):
        return config
    return {**config, **override}


def _cost_floor_pct(config: dict[str, Any]) -> float:
    """The round-trip-cost floor as a fraction of entry (0.0 when disabled).

    Reuses ``edge_vs_cost_round_trip_bps`` so the stop floor and the edge-vs-cost
    entry gate read the SAME cost number. ``min_stop_cost_mult <= 0`` disables it.
    """
    mult = float(config.get("min_stop_cost_mult", _DEFAULT_MIN_STOP_COST_MULT))
    if mult <= 0:
        return 0.0
    round_trip_bps = float(config.get("edge_vs_cost_round_trip_bps", _DEFAULT_ROUND_TRIP_BPS))
    return mult * round_trip_bps / _BPS


def min_stop_distance(entry_px: float, config: dict[str, Any]) -> float:
    """The protective-stop floor as an absolute distance (Bug 3, SPEC-009 S3).

    The wider of two floors: the ``min_atr_pct`` noise floor and the round-trip
    cost floor (``min_stop_cost_mult`` × cost). Public because the same floor
    gates strategy stop HINTS (M1, ``exits.trade_intent_hints``): a hint tighter
    than this would size LARGER via stop-derived sizing — the one direction that
    loosens risk. Resolves the interval overlay so the hint floor is also
    interval-aware.
    """
    cfg = _resolve_interval_config(config)
    min_pct = float(cfg.get("min_atr_pct", _DEFAULT_MIN_ATR_PCT))
    return entry_px * max(min_pct, _cost_floor_pct(cfg))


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
    """Prefer a Level-2 structural stop when it is WIDER than the bare ATR stop.

    DoopieCash Level-2 (``Docs/Reference/DoopieCash-Method.md`` §3.2): the stop
    sits one buffer BEYOND the relevant published range level — support
    (``range_key_lower``/``range_low``) below a LONG, resistance
    (``range_key_upper``/``range_high``) above a SHORT — so the Level-1 stop-hunt
    wick that pierces the obvious level cannot reach it. It is chosen ONLY when
    that places the stop FARTHER from entry than the floored ``k*ATR`` stop;
    structure that is tighter is ignored (a tighter stop sizes the position
    LARGER via stop-derived sizing — the one direction that loosens risk).

    Failure-safe: ``structure_anchor`` off, or absent/None/degenerate range levels
    (warmup), or a non-positive level -> the unchanged ATR stop.
    """
    if not bool(config.get("structure_anchor", _DEFAULT_STRUCTURE_ANCHOR)):
        return _BASIS_ATR, atr_stop_px, atr_distance

    level = _structure_level(side, features, config)
    if level is None or level <= 0:
        return _BASIS_ATR, atr_stop_px, atr_distance

    buffer_pct = float(config.get("structure_buffer_pct", _DEFAULT_STRUCTURE_BUFFER_PCT))
    structure_px = _structure_stop_px(level, side, buffer_pct)
    structure_distance = abs(entry_px - structure_px)
    # Level-2: take structure ONLY when it is WIDER than the (floored) ATR stop.
    # Never tighter — the ATR distance is already floored at min_atr_pct, so the
    # chosen stop can never sit inside the noise band or size the position up.
    if structure_distance > atr_distance:
        return _BASIS_STRUCTURE, structure_px, structure_distance
    return _BASIS_ATR, atr_stop_px, atr_distance


def _structure_level(
    side: str, features: dict[str, Any], config: dict[str, Any]
) -> float | None:
    """The published range level that anchors the structural stop for this side.

    LONG reads support below (``range_key_lower`` / ``range_low``); SHORT reads
    resistance above (``range_key_upper`` / ``range_high``). ``structure_level``
    selects the inner key level ("key", default) or the range extreme ("extreme").
    Returns None when the chosen key is absent or None (warmup) — NOTE the snapshot
    keys are ``range_key_*`` (NOT the ``RangeLevels`` dataclass ``key_*`` fields).
    """
    which = str(config.get("structure_level", _DEFAULT_STRUCTURE_LEVEL)).strip().lower()
    if _is_long(side):
        key = "range_low" if which == "extreme" else "range_key_lower"
    else:
        key = "range_high" if which == "extreme" else "range_key_upper"
    raw = features.get(key)
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _structure_stop_px(level: float, side: str, buffer_pct: float) -> float:
    """Place the stop buffer_pct beyond ``level`` in the loss direction (Level-2)."""
    return level * (1 - buffer_pct) if _is_long(side) else level * (1 + buffer_pct)
