"""Deterministic portfolio allocator — rules-first, no AI, no I/O.

compute_allocation(regime_by_symbol, metrics, config, ts_ms) → AllocationConfig

Three steps (per M3.1 brief §What):
  1. Active set from the regime floor  — regime_rules lookup → base active set.
  2. Expectancy tilt                   — clamp(multiplier, band) per (setup_id, count).
  3. Normalize + floors + max_concurrent — drop sub-floor; top-N by weight.

Pure: no Redis, no DB, no clock reads. Deterministic: same inputs → same output.
"""
from __future__ import annotations

import uuid

from allocator.config import AllocationConfig
from allocator.families import resolve_families

# HL known setups — fee-surviving setups only.
# Pruned 2026-06-23 (Phase P): hl_abrupte_ontsnapping (net-neg every interval),
#   hl_onderbreking (NO-GO A2 — fails OOS + bear). Code retained; re-enable =
#   add to strategies_enabled + allocator_regime_rules in both config homes.
# Paused 2026-06-20: hl_trend_continuation (net-negative bleeder).
_ALL_KNOWN_SETUPS: list[str] = [
    "hl_trend_continuation",
    "hl_breakout",
    "hl_mean_reversion",
    "hl_range_reversion",
    "hl_v_reversal",
    "hl_ewmac",  # B1 — systematic EWMA-crossover trend (GO @ 1d, 2026-06-23)
    "hl_funding_carry",  # B2 — carry sleeve, DORMANT pending harness GO (2026-06-23)
]

# Default tilt band if not supplied in config
_DEFAULT_TILT_MIN = 0.5
_DEFAULT_TILT_MAX = 1.5
_DEFAULT_MIN_SAMPLE = 10


def compute_allocation(
    regime_by_symbol: dict[str, str],
    metrics: dict[str, dict],
    config: dict,
    ts_ms: int,
) -> AllocationConfig:
    """Compute a deterministic AllocationConfig from regime + per-strategy metrics.

    Parameters
    ----------
    regime_by_symbol:
        Mapping of symbol → regime string (e.g. {"BTC": "TRENDING"}).
        Empty dict or missing keys → treats as "unknown".
    metrics:
        Per-setup_id metric dict, keyed by setup_id.
        Expected fields: {"avg_realized_R": float, "count": int}.
        ``avg_realized_R`` is the expectancy-R signal to tilt on; the allocator
        is agnostic to how it was measured. As of A3 (Net-Edge Reset) the
        HLAllocatorAgent feeds NET-of-fee expectancy here, so a gross-positive
        but net-negative setup tilts < 1.0 instead of being up-weighted.
        Missing or empty → neutral tilt (multiplier = 1.0).
    config:
        Risk-config dict containing the allocator_* knobs (from hl_default_risk_config).
    ts_ms:
        Wall-clock milliseconds for this snapshot (passed in, not read here).

    Returns
    -------
    AllocationConfig with source="deterministic".
    """
    regime_rules: dict[str, list[str]] = config.get("allocator_regime_rules", {})
    min_weight_share: float = float(config.get("allocator_min_weight_share_of_equal", 0.25))
    max_concurrent: int = int(config.get("allocator_max_concurrent_strategies", 3))
    tilt_min: float = float(config.get("allocator_tilt_min_multiplier", _DEFAULT_TILT_MIN))
    tilt_max: float = float(config.get("allocator_tilt_max_multiplier", _DEFAULT_TILT_MAX))
    min_sample: int = int(config.get("allocator_min_sample", _DEFAULT_MIN_SAMPLE))
    family_overrides: dict[str, str] = config.get("allocator_family_overrides", {})

    # ── Step 1: PER-SYMBOL active set from each symbol's own regime (WI-3) ─────
    # Each symbol is routed against ITS regime's active set, not a single
    # portfolio-dominant regime — so a RANGE symbol and a TRENDING symbol each
    # get their correct setups instead of one symbol's regime overriding both.
    #
    # The portfolio-dominant regime still builds the flat back-compat maps:
    # `weights` (portfolio-level split for symbol-less consumers, e.g. the
    # dashboard) and the flat `active` union, so OLD consumers never wrongly
    # suppress a setup live somewhere. SIZING consumers route per symbol via
    # `weights_by_symbol` (built in the loop below) — the flat split reads 0.0
    # for setups funded only by a non-dominant symbol's regime.
    dominant = _pick_dominant_regime(regime_by_symbol, regime_rules)
    base_active_set: list[str] = regime_rules.get(dominant, regime_rules.get("unknown", _ALL_KNOWN_SETUPS[:]))

    # ── Step 2: expectancy tilt (portfolio-global) ───────────────────────────
    raw_weights: dict[str, float] = {}
    for setup_id in base_active_set:
        raw_weights[setup_id] = _tilt_weight(setup_id, metrics, min_sample, tilt_min, tilt_max)

    # ── Step 3: normalize, floors, max_concurrent (portfolio-global) ─────────
    active_ids, final_weights = _normalize_and_filter(
        raw_weights, min_weight_share, max_concurrent
    )

    # Per-symbol active + weight maps: each configured symbol → its OWN regime's
    # active set and normalized capital split (same normalize/floor/cap rules as
    # the global pass). Publishing the weights per symbol closes the weight-0
    # trap: a setup active only for a non-dominant symbol's regime would read
    # 0.0 from the flat map and size every signal to zero.
    active_by_symbol: dict[str, dict[str, bool]] = {}
    weights_by_symbol: dict[str, dict[str, float]] = {}
    union_active: set[str] = set()
    for symbol, regime in regime_by_symbol.items():
        label = (regime or "unknown").strip() or "unknown"
        sym_set: list[str] = regime_rules.get(label, regime_rules.get("unknown", _ALL_KNOWN_SETUPS[:]))
        sym_raw = {sid: _tilt_weight(sid, metrics, min_sample, tilt_min, tilt_max) for sid in sym_set}
        sym_active_ids, sym_weights = _normalize_and_filter(sym_raw, min_weight_share, max_concurrent)
        # Every known setup is listed explicitly (False / 0.0 when inactive) so
        # callers never fall through to the fail-safe defaults for a known setup.
        all_for_symbol = set(_ALL_KNOWN_SETUPS) | set(sym_set)
        active_by_symbol[symbol] = {sid: (sid in sym_active_ids) for sid in all_for_symbol}
        weights_by_symbol[symbol] = {sid: sym_weights.get(sid, 0.0) for sid in all_for_symbol}
        union_active |= sym_active_ids

    # Build flat active dict — back-compat fallback. Union across symbols so a
    # setup active for ANY symbol reads active to a symbol-less caller. When the
    # allocator has no symbols (empty input) the dominant-regime set is used.
    flat_active_ids = union_active if regime_by_symbol else active_ids
    all_setups = set(_ALL_KNOWN_SETUPS) | set(base_active_set)
    for sym_map in active_by_symbol.values():
        all_setups |= set(sym_map.keys())
    active: dict[str, bool] = {sid: (sid in flat_active_ids) for sid in all_setups}
    weights: dict[str, float] = {sid: final_weights.get(sid, 0.0) for sid in all_setups}

    # Families only for active setups (portfolio-global view)
    families = resolve_families(active_ids | union_active, family_overrides)
    # Pad with "unknown" for the inactive ones (keeps the shape consistent)
    for sid in all_setups:
        if sid not in families:
            families[sid] = "unknown"

    return AllocationConfig(
        allocator_id=str(uuid.uuid4()),
        ts_ms=ts_ms,
        source="deterministic",
        regime_by_symbol=dict(regime_by_symbol),
        active=active,
        weights=weights,
        families=families,
        active_by_symbol=active_by_symbol,
        weights_by_symbol=weights_by_symbol,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _pick_dominant_regime(
    regime_by_symbol: dict[str, str],
    regime_rules: dict[str, list[str]],
) -> str:
    """Return the dominant regime label across symbols.

    A regime mapped to an EMPTY active set (e.g. VOLATILE — handled per-symbol by
    the risk-agent veto) must not set portfolio policy while any symbol is in a
    tradeable regime: otherwise one chaotic symbol blanks the whole book for the
    full allocator window. Such regimes are excluded from the vote unless every
    symbol is in one — only then does the book go flat.

    Tie-breaking: highest count first, then lexicographic label (deterministic).
    Falls back to "unknown" when regime_by_symbol is empty or all labels
    are missing/blank.
    """
    if not regime_by_symbol:
        return "unknown"

    labels: list[str] = []
    for regime in regime_by_symbol.values():
        label = (regime or "unknown").strip() or "unknown"
        labels.append(label)

    # Prefer regimes that actually permit trading; fall back to the full pool
    # only when no symbol is tradeable (all map to an empty active set).
    tradeable = [label for label in labels if regime_rules.get(label)]
    pool = tradeable or labels

    counts: dict[str, int] = {}
    for label in pool:
        counts[label] = counts.get(label, 0) + 1

    # Deterministic tie-break: highest count first, then lexicographic label
    return max(counts, key=lambda r: (counts[r], r))


def _tilt_weight(
    setup_id: str,
    metrics: dict[str, dict],
    min_sample: int,
    tilt_min: float,
    tilt_max: float,
) -> float:
    """Compute the raw (pre-normalization) weight for one active setup.

    Base weight = 1.0.  Apply a monotonic multiplier derived from avg_realized_R
    if count >= min_sample, else neutral multiplier = 1.0.  Multiplier clamped
    to [tilt_min, tilt_max].

    The mapping is additive: multiplier = 1.0 + avg_realized_R (clamped).
    avg_realized_R typically lives in [-2, +2] R; we clamp the result so the
    allocator cannot amplify luck on a short streak. Since A3 the fed
    avg_realized_R is net-of-fee (see compute_allocation), so a net-negative
    setup yields a multiplier < 1.0.
    """
    m = metrics.get(setup_id)
    if m is None:
        return 1.0

    count = int(m.get("count", 0))
    if count < min_sample:
        return 1.0  # neutral — not enough data (Vision §10)

    avg_r: float = float(m.get("avg_realized_R", 0.0))
    # Additive tilt: 1.0 + avg_realized_R, bounded to [tilt_min, tilt_max]
    multiplier = max(tilt_min, min(tilt_max, 1.0 + avg_r))
    return multiplier


def _normalize_and_filter(
    raw_weights: dict[str, float],
    min_weight_share_of_equal: float,
    max_concurrent: int,
) -> tuple[set[str], dict[str, float]]:
    """Normalize raw weights, drop starved strategies, enforce top-N.

    The starvation threshold is a FRACTION OF AN EQUAL SHARE, not an absolute
    normalized weight: with ``n`` candidates an equal share is ``1/n``, so the
    effective floor is ``min_weight_share_of_equal / n``. It therefore scales with
    roster size — the knob answers "how far below its fair share may a setup fall
    before we bench it rather than starve it", which is the question the guard was
    always documented as asking.

    An absolute floor could not answer that question at two roster sizes at once.
    At 0.25 absolute it equalled a fair share exactly at n=4 (so any down-tilt
    benched a setup) and exceeded it at n>=5 (so EVERY candidate failed, the
    empty-survivors fallback kept one, and a 5-wide book silently collapsed to a
    1-wide one). Expressed as a share, a sub-1.0 knob can never drop the whole
    field: weights sum to 1.0, so at least one is always >= the mean 1/n, which is
    above the floor. The fallback below is kept as belt-and-braces but is
    unreachable for any ``min_weight_share_of_equal < 1.0``.

    Returns (active_ids, normalized_weight_dict).  active_ids is the set that
    survived both the floor filter and max_concurrent cap.
    """
    if not raw_weights:
        return set(), {}

    total = sum(raw_weights.values())
    if total <= 0.0:
        # All weights non-positive — equal share among all
        n = len(raw_weights)
        normed = {sid: 1.0 / n for sid in raw_weights}
    else:
        normed = {sid: w / total for sid, w in raw_weights.items()}

    # Drop strategies starved to below their share of an equal split
    equal_share = 1.0 / len(normed)
    floor = min_weight_share_of_equal * equal_share
    survivors = {sid: w for sid, w in normed.items() if w >= floor}

    if not survivors:
        # Unreachable while min_weight_share_of_equal < 1.0 (see docstring); kept
        # so a misconfigured >= 1.0 knob degrades to one setup instead of none.
        best = max(normed, key=lambda s: normed[s])
        survivors = {best: normed[best]}

    # Apply max_concurrent cap: keep the top-N by weight (descending, deterministic tie-break)
    if len(survivors) > max_concurrent:
        ranked = sorted(survivors, key=lambda s: (-survivors[s], s))
        survivors = {s: survivors[s] for s in ranked[:max_concurrent]}

    # Re-normalize after trimming (so active weights sum to 1.0)
    survivor_total = sum(survivors.values())
    if survivor_total > 0.0:
        survivors = {sid: w / survivor_total for sid, w in survivors.items()}

    return set(survivors.keys()), survivors
