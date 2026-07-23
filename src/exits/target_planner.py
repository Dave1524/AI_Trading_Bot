"""Take-profit target planner — asymmetric, net-of-costs, expectancy-based
(SPEC-009 S5, S5.1, S5.2, S5.3, S7).

Pure, rule-based. Computes a minimum-R take-profit target before entry, then
applies a NET-OF-COSTS expectancy screen that REPLACES the old "reward:risk >=
2:1" rule (SPEC-009 S7): a target is accepted only when its expected R, after
fees + slippage + funding, clears ``min_net_r``.

NO Redis, NO ``contracts`` imports, NO runtime import of ``pre_trade.context``
(the context builder imports ``TargetPlan`` from here under TYPE_CHECKING — the
dependency stays one-way). Callers pass the ``StopPlan`` (Story 02), the parsed
feature snapshot, and the target-planner config sub-dict.

R-unit accounting is size-independent: gross target, initial R, fees, slippage
and funding all scale linearly with size, so the per-R screen is expressed
purely in price space (entry_px, stop_distance, bps, funding_rate).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from exits.tp_split_policy import TPSplitPolicy

if TYPE_CHECKING:
    from exits.stop_engine import StopPlan

logger = logging.getLogger(__name__)

REGIME_TRENDING = "TRENDING"
REGIME_RANGE = "RANGE"
REGIME_VOLATILE = "VOLATILE"

_BPS = 10_000.0
_FUNDING_PERIODS_PER_DAY = 8.0  # features funding_rate is the 8h rate (SPEC-009 S5.1)

# Documented in-calculator defaults (SPEC-009 S5, S13). Used when the config dict
# is missing a key so a missing/partial dict never crashes the trading path.
_DEFAULT_MIN_R = 1.5
_DEFAULT_MIN_R_RANGE = 2.0
_DEFAULT_MIN_NET_R = 0.5
_DEFAULT_STRUCTURE_TARGET = True

_BASIS_ARITHMETIC = "arithmetic"
_BASIS_STRUCTURE = "structure"

# Published snapshot keys for the structural range levels (DoopieCash "5 levels").
# A target is the nearest of these in the profit direction that clears min_net_r.
# Order is unimportant — selection sorts by distance.
_STRUCTURE_TARGET_KEYS = (
    "range_mid",
    "range_key_upper",
    "range_key_lower",
    "range_high",
    "range_low",
)
_DEFAULT_K_TRAIL = 3.0
_DEFAULT_PARTIAL_TRENDING = 0.0
_DEFAULT_PARTIAL_RANGE = 0.5
_DEFAULT_BREAKEVEN_AT_R = 1.0
_DEFAULT_BREAKEVEN_ENABLED = True
_DEFAULT_TIME_STOP_SEC = 3600
_DEFAULT_TIME_STOP_SEC_RANGE = 1800
_DEFAULT_SLIPPAGE_BPS_LEG = 5.0
# Public: the HL taker fee per leg, mirrored (not redefined) by defaults.yaml
# hyperliquid.exits.target_planner.taker_fee_entry_bps/taker_fee_exit_bps. The
# backtest cost model resolves its fee from here via config.hl_runtime_defaults
# rather than restating 2.5 — one owner, so live and research cannot price a fill
# differently (HL PR-25 slice 3, P5).
TAKER_FEE_BPS_PER_LEG = 2.5
_DEFAULT_TAKER_FEE_BPS_LEG = TAKER_FEE_BPS_PER_LEG
# Public: the honest realized SLIPPAGE per leg — one owner, shared by the paper
# executor's fill accounting and the backtest cost model (backtest.config_adapter
# derives its slip from here). Together with the fee leg it makes the 12 bps honest
# round trip (2.5 fee + 3.5 slip per leg × 2). NOT the pre-trade net-expectancy
# SCREEN buffer (_DEFAULT_SLIPPAGE_BPS_LEG above) — that is a different, more
# conservative knob that decides whether to trade, not the realized fill cost.
HONEST_SLIPPAGE_BPS_PER_LEG = 3.5
# Fixed market-impact add-on per leg on top of half-spread when a live spread is
# available. 0.0 today: the 3.5 default already folds impact into one number.
FIXED_IMPACT_BPS_PER_LEG = 0.0
_DEFAULT_EXPECTED_HOLD_HOURS = 4.0


@dataclass
class TargetPlan:
    """A take-profit plan computed before entry (SPEC-009 S5)."""

    regime: str                            # TRENDING | RANGE
    gross_target_1_px: float               # before cost deduction
    net_target_1_px: float                 # after cost deduction
    trailing_atr_multiplier: float | None  # None = fixed target; non-None = Chandelier k
    partial_size_pct: float                # 0.0 = no partial; e.g. 0.5 = 50% at T1
    breakeven_at_r: float                  # move stop to BE when MFE reaches this R
    breakeven_enabled: bool                # tunable (SPEC-009 S5.2)
    time_stop_sec: int                     # 0 = disabled
    expected_net_r: float                  # net R at first target (must be > 0)
    cost_deduction_r: float                # total cost in R units (stored for MAE/MFE)
    # M0.1 multi-tranche ladder (empty = legacy single target). Rung k sits at
    # entry ± k·d₁ where d₁ = |net_target_1 − entry| (DoopieCash 1·1·2 spacing);
    # fractions are of the INITIAL position size (runner fraction excluded).
    targets_px: tuple[float, ...] = ()
    tranche_fractions: tuple[float, ...] = ()
    # Phase 1 (HL structural-R): "arithmetic" = net_target_1_px is the min_r/min_r_range
    # floor minus costs (warmup / no structural level qualifies); "structure" = it is the
    # nearest published range level in the profit direction that still clears min_net_r.
    target_basis: str = "arithmetic"


def compute_target_plan(
    stop_plan: "StopPlan | None",
    entry_px: float,
    side: str,
    features: dict[str, Any],
    config: dict[str, Any],
    tp_split: TPSplitPolicy | None = None,
) -> TargetPlan | None:
    """Compute the take-profit plan for an HL perps entry.

    ``tp_split`` (M0.1) requests a multi-tranche ladder: ``targets_px`` gets one
    rung per priced tranche and ``tranche_fractions`` the matching fractions of
    initial size. None keeps the legacy single-target plan (empty ladder).

    Returns None (never raises) when:
      - ``stop_plan`` is None or its regime is VOLATILE (no trade in lockout),
      - ATR is missing/None from features (warmup),
      - ``entry_px`` <= 0 or ``stop_plan.stop_distance`` <= 0,
      - the net target after costs fails the ``min_net_r`` expectancy gate.
    """
    try:
        return _build_plan(stop_plan, entry_px, side, features, config, tp_split)
    except Exception:  # never raise into the trading path (SPEC-009 S9)
        logger.exception("compute_target_plan failed; returning None (failure-safe)")
        return None


def _build_plan(
    stop_plan: "StopPlan | None",
    entry_px: float,
    side: str,
    features: dict[str, Any],
    config: dict[str, Any],
    tp_split: TPSplitPolicy | None,
) -> TargetPlan | None:
    if not _inputs_valid(stop_plan, entry_px):
        return None
    if _read_atr(features) is None:
        return None

    regime = _resolve_regime(stop_plan.regime)
    if regime == REGIME_VOLATILE:
        return None

    r_dist = stop_plan.stop_distance
    gross_r = _gross_target_r(regime, config)
    cost_r = _cost_r(entry_px, r_dist, features, config)
    arith_net_r = gross_r - cost_r

    # Phase 1: prefer the nearest structural level in the profit direction that
    # clears min_net_r after costs (the dollar lever — aim at a real level rather
    # than an arithmetic multiple price never reaches). Demote arithmetic to the
    # fallback when no level qualifies / warmup.
    structural = _structural_net_target(entry_px, side, r_dist, cost_r, features, config)
    if structural is not None:
        struct_px, struct_net_r = structural
        return _assemble(
            regime, entry_px, side, r_dist, struct_px, struct_net_r, cost_r,
            gross_r, _BASIS_STRUCTURE, config, tp_split,
        )

    # Arithmetic fallback: the min_r/min_r_range floor minus costs must itself
    # clear the net-of-costs expectancy gate, else no trade.
    if arith_net_r < _min_net_r(config):
        return None
    arith_px = _target_px(entry_px, side, r_dist, arith_net_r)
    return _assemble(
        regime, entry_px, side, r_dist, arith_px, arith_net_r, cost_r,
        gross_r, _BASIS_ARITHMETIC, config, tp_split,
    )


def _assemble(
    regime: str,
    entry_px: float,
    side: str,
    r_dist: float,
    net_target_1_px: float,
    net_r: float,
    cost_r: float,
    gross_r: float,
    target_basis: str,
    config: dict[str, Any],
    tp_split: TPSplitPolicy | None,
) -> TargetPlan:
    return TargetPlan(
        regime=regime,
        # gross_target_1_px stays the ARITHMETIC min-R floor target (entry ± gross_r
        # × stop_distance): the reference the cost screen + downstream R accounting
        # are framed in, independent of whether the live first target is structural.
        gross_target_1_px=_target_px(entry_px, side, r_dist, gross_r),
        net_target_1_px=net_target_1_px,
        trailing_atr_multiplier=_trailing_multiplier(regime, config),
        partial_size_pct=_partial_size_pct(regime, config),
        breakeven_at_r=float(config.get("breakeven_at_r", _DEFAULT_BREAKEVEN_AT_R)),
        breakeven_enabled=bool(config.get("breakeven_enabled", _DEFAULT_BREAKEVEN_ENABLED)),
        time_stop_sec=_time_stop_sec(regime, config),
        expected_net_r=net_r,
        cost_deduction_r=cost_r,
        targets_px=_ladder_px(entry_px, side, net_target_1_px, tp_split),
        tranche_fractions=tp_split.priced_fractions if tp_split else (),
        target_basis=target_basis,
    )


def _ladder_px(
    entry_px: float, side: str, net_target_1_px: float, tp_split: TPSplitPolicy | None
) -> tuple[float, ...]:
    """Priced TP rungs at entry ± k·d₁ (k = 1..n_priced); rung 1 == net target 1."""
    if tp_split is None:
        return ()
    d1 = abs(net_target_1_px - entry_px)
    sign = 1.0 if _is_long(side) else -1.0
    return tuple(entry_px + sign * k * d1 for k in range(1, tp_split.n_priced + 1))


def _inputs_valid(stop_plan: "StopPlan | None", entry_px: float) -> bool:
    if stop_plan is None or entry_px <= 0:
        return False
    return stop_plan.stop_distance > 0


def _read_atr(features: dict[str, Any]) -> float | None:
    """ATR gates the plan (warmup -> None). Chandelier is computed live in Story 06."""
    raw = features.get("atr_1m")
    if raw is None:
        return None
    atr = float(raw)
    return atr if atr > 0 else None


def _resolve_regime(raw: Any) -> str:
    token = str(raw or "").strip().upper()
    if "TREND" in token:
        return REGIME_TRENDING
    if "VOLATIL" in token:
        return REGIME_VOLATILE
    return REGIME_RANGE  # RANGE + unknown -> conservative fixed target


def _is_long(side: str) -> bool:
    return side.upper() == "LONG"


def _target_px(entry_px: float, side: str, r_dist: float, r_mult: float) -> float:
    distance = r_mult * r_dist
    return entry_px + distance if _is_long(side) else entry_px - distance


def _gross_target_r(regime: str, config: dict[str, Any]) -> float:
    """Minimum-R floor (SPEC-009 S5.1). RANGE may use a wider fixed floor."""
    floor = float(config.get("min_r", _DEFAULT_MIN_R))
    if regime == REGIME_RANGE:
        return float(config.get("min_r_range", _DEFAULT_MIN_R_RANGE))
    return float(config.get("min_r_trending", floor))


def _min_net_r(config: dict[str, Any]) -> float:
    return float(config.get("min_net_r", _DEFAULT_MIN_NET_R))


def _structural_net_target(
    entry_px: float,
    side: str,
    r_dist: float,
    cost_r: float,
    features: dict[str, Any],
    config: dict[str, Any],
) -> tuple[float, float] | None:
    """The nearest published structural level in the profit direction that clears
    ``min_net_r`` after costs — returns ``(target_px, net_r)`` or None.

    DoopieCash "target the next level" (§4.3): aim at a real level instead of an
    arithmetic multiple price never reaches. ``net_r = distance/r_dist − cost_r``
    (the cost is the stop-derived round-trip already computed by ``_cost_r``;
    size cancels, so R is pure price geometry). Failure-safe: ``structure_target``
    off, no level on the profit side, or none clearing the floor -> None (the
    caller uses the arithmetic floor / no-trade fallback). Warmup levels are None
    and excluded.
    """
    if not bool(config.get("structure_target", _DEFAULT_STRUCTURE_TARGET)):
        return None
    if r_dist <= 0:
        return None
    min_net_r = _min_net_r(config)
    long = _is_long(side)
    best: tuple[float, float] | None = None  # (distance, target_px)
    for key in _STRUCTURE_TARGET_KEYS:
        raw = features.get(key)
        if raw is None:
            continue
        try:
            level = float(raw)
        except (TypeError, ValueError):
            continue
        distance = (level - entry_px) if long else (entry_px - level)
        if distance <= 0:  # level on the wrong side of entry (or at entry)
            continue
        net_r = (distance / r_dist) - cost_r
        if net_r < min_net_r:
            continue
        if best is None or distance < best[0]:
            best = (distance, level)
    if best is None:
        return None
    target_px = best[1]
    net_r = (best[0] / r_dist) - cost_r
    return target_px, net_r


def _trailing_multiplier(regime: str, config: dict[str, Any]) -> float | None:
    if regime == REGIME_TRENDING:
        return float(config.get("k_trail", _DEFAULT_K_TRAIL))
    return None  # RANGE: fixed target, no Chandelier


def _partial_size_pct(regime: str, config: dict[str, Any]) -> float:
    if regime == REGIME_RANGE:
        return float(config.get("partial_size_pct_range", _DEFAULT_PARTIAL_RANGE))
    return float(config.get("partial_size_pct_trending", _DEFAULT_PARTIAL_TRENDING))


def _time_stop_sec(regime: str, config: dict[str, Any]) -> int:
    if regime == REGIME_RANGE:
        return int(config.get("time_stop_sec_range", _DEFAULT_TIME_STOP_SEC_RANGE))
    return int(config.get("time_stop_sec", _DEFAULT_TIME_STOP_SEC))


def _cost_r(entry_px: float, r_dist: float, features: dict[str, Any], config: dict[str, Any]) -> float:
    """Total round-trip cost in R units (SPEC-009 S5.1, S6).

    All three components are price-fraction * entry_px / stop_distance, which is
    the per-unit cost expressed in R (size cancels). Slippage is derived from the
    live ``spread_bps`` feature when present, else the config bps fallback.
    """
    px_per_r = entry_px / r_dist
    fee_frac = _fee_bps(config) / _BPS
    slip_frac = _slippage_bps(features, config) / _BPS
    funding_frac = _funding_fraction(features, config)
    return (fee_frac + slip_frac + funding_frac) * px_per_r


def _fee_bps(config: dict[str, Any]) -> float:
    entry = float(config.get("taker_fee_entry_bps", _DEFAULT_TAKER_FEE_BPS_LEG))
    exit_ = float(config.get("taker_fee_exit_bps", _DEFAULT_TAKER_FEE_BPS_LEG))
    return entry + exit_


def _slippage_bps(features: dict[str, Any], config: dict[str, Any]) -> float:
    """Expected round-trip slippage. Prefer the live spread; one full spread ≈
    crossing the half-spread on each of entry and exit (SPEC-009 S5.1)."""
    spread = features.get("spread_bps")
    if spread is not None and float(spread) >= 0:
        return float(spread)
    entry = float(config.get("entry_slippage_bps", _DEFAULT_SLIPPAGE_BPS_LEG))
    exit_ = float(config.get("exit_slippage_bps", _DEFAULT_SLIPPAGE_BPS_LEG))
    return entry + exit_


def _funding_fraction(features: dict[str, Any], config: dict[str, Any]) -> float:
    """Funding accrued over the expected hold, as a price fraction.

    ``funding_rate`` in features is the 8h HL rate; per-hour = rate/8. Funding is
    a cost regardless of side for the net-target screen (SPEC-009 S5.1) — its
    magnitude reduces expectancy on either book.
    """
    rate = features.get("funding_rate")
    if rate is None:
        return 0.0
    hold_hours = float(config.get("expected_hold_hours", _DEFAULT_EXPECTED_HOLD_HOURS))
    per_hour = abs(float(rate)) / _FUNDING_PERIODS_PER_DAY
    return per_hour * hold_hours
