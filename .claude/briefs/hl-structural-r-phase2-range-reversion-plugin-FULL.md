# Phase 2 (FULL) — `hl_range_reversion` plugin (structural-R program)

> Promoted from the half-page roadmap (`hl-structural-r-phase2-range-reversion-plugin.md`) now that
> Phase 1 landed and the structural stop/target seams are stable. This is the implementable brief.
> Strictly **HL-isolated** — touches only Hyperliquid-side code; ZERO Polymarket or `config.risk.*`
> changes; HL code imports from `src/domain/` only (NEVER `src/contracts/`).

## Why / dependency (unchanged from roadmap, now grounded)

The structural no-trade-zone veto (`src/risk/hl_no_trade_zone.py`, snag #50, enabled by default) reads
`range_pct` and blocks the bad entries:
- **mid-range chop** — `no_trade_zone_mid_low (0.40) <= range_pct <= no_trade_zone_mid_high (0.60)`
  → `no_trade_zone_mid_range`;
- **LONG chasing the top** — `range_pct >= no_trade_zone_long_max (0.70)` → `no_trade_zone_long_extended`;
- **SHORT chasing the bottom** — `range_pct <= no_trade_zone_short_min (0.30)` → `no_trade_zone_short_extended`.

It **leaves the good extremes open**: a LONG at `range_pct < 0.40` (near support) and a SHORT at
`range_pct > 0.60` (near resistance) both pass the veto. But **no live strategy systematically enters
there** — `hl_trend_continuation` chases tops (long-only, ADX-gated), `hl_v_reversal` needs a V shape,
`hl_abrupte_ontsnapping`/`hl_onderbreking` are break/continuation plays, `hl_mean_reversion` is the legacy
z-score strategy (no structural-level anchoring). So there is a book-sanctioned entry that nothing fills
(DoopieCash §5.2 "longs enter below the no-trade zone, as close to the range line as possible").

This is the **entry-quality / bigger-captured-move lever** — purely additive (a new registered plugin),
never a modification of the core path or the existing strategies.

## Goal

A new registered strategy plugin `hl_range_reversion` that:
- **enters the range extremes** — LONG when `range_pct <= ~0.20` (deep at support), SHORT when
  `range_pct >= ~0.80` (deep at resistance);
- only after a **conservative falling-knife confirmation gate** so it is not catching a knife;
- emits a **structural `stop_px` hint = Level-2 beyond the range extreme** (reusing the Phase-1
  convention) and a **first `targets` hint = `range_mid`** (reachable, the planner's structural path
  handles the rest);
- declares the **mean-reversion (`reversion`) family** and is allocator-eligible in the **RANGE and
  `unknown`** regimes.

## What it produces / consumes (the strategy contract)

- **Consumes**: a feature snapshot dict (`OnlineFeatureEngine.get_snapshot()` shape). Reads
  `range_pct`, `range_low`, `range_high` (structural range layer — `src/features/online.py` lines
  123-128 / 204-210, populated from `RangeLevels` after `range_min_bars` closed 1m bars; `None` during
  warmup), plus `mark_px`/`oracle_px` and `l2_imbalance` for the confirmation gate, and `atr_1m`/`adx_1m`/
  `spread_bps` for the mandatory `RegimeFilter.volatility_lockout`.
- **Produces**: a `strategy.base.Signal` with `side`, `size=default_size` (placeholder — sizing is the
  risk agent's job), `confidence`, `setup_id="hl_range_reversion"`, `management_profile` (resolved from
  config), the `stop_px` hint, the `targets` hint, a `rationale`, and `entry_conditions`
  (`ConditionStatus` list, per the M2.3 diagnostic convention used by `abrupte_ontsnapping`).
- **Never raises** into the trading path; returns `None` on lockout / warmup / unmet gate.

Mirror the structure of `src/strategy/plugins/abrupte_ontsnapping.py` (range-feature reader + enriched
Signal + `entry_conditions`) and `src/strategy/plugins/v_reversal.py` (structural `stop_px` hint pattern,
`_stop_px` bps-buffer helper, dynamic-confidence option).

## Entry band (the headline decision — baked in)

| Side  | Entry condition                              | Default knob                          |
|-------|----------------------------------------------|---------------------------------------|
| LONG  | `range_pct <= range_reversion_long_max`      | `range_reversion_long_max = 0.20`     |
| SHORT | `range_pct >= range_reversion_short_min`     | `range_reversion_short_min = 0.80`    |

These are intentionally **deeper than the veto's allowed zone** (LONG `<0.40`, SHORT `>0.60`) so the
plugin enters only the *extreme* edge, not the whole non-vetoed band — leaving the 0.20–0.40 / 0.60–0.80
shoulders to the trend/break strategies. Read both via `config.get(...)` with the defaults above.

## Falling-knife confirmation gate (the load-bearing decision — baked in)

Entering a range extreme is, by construction, fading a move that is still pushing toward the edge. Without
a confirmation the plugin would systematically catch knives. **Bake in an L2-imbalance-against-the-move
gate as the default** (cheap, already a feature, mirrors every other plugin's direction gate, fail-safe):

- **LONG** (fading a push DOWN into support): require buyers stepping in — `l2_imbalance >= +imbalance_min`.
- **SHORT** (fading a push UP into resistance): require sellers stepping in — `l2_imbalance <= -imbalance_min`.
- Default `range_reversion_imbalance_min = 0.10` (stricter than the 0.05 some plugins use — counter-trend
  fades warrant a higher bar; matches the `_DEFAULT_STRATEGY_CONFIG["imbalance_min"] = 0.10` house default).
- **Missing `l2_imbalance` → return None** (no confirmation possible → no trade; consistent with
  `v_reversal`/`abrupte_ontsnapping`).

Document a **secondary confirmation option as a known gap, not built now**: a *rejection close* (a 1m bar
that pierces below `range_low`/above `range_high` intrabar but closes back inside the range — the classic
DoopieCash "afwijzing" / rejection wick). That needs intrabar high/low vs close which the snapshot does not
expose per-bar today; leave it as a documented follow-up exactly like `abrupte_ontsnapping`'s "void-retest
zone" gap. The L2-imbalance gate is the shippable, conservative default; tune both against the soak.

> Rationale for L2-imbalance-against-the-move as the default: it is the same primitive the baseline
> strategies and `v_reversal` already gate on, it is always present on a fresh snapshot, and it directly
> encodes "the knife has stopped" (flow has flipped toward the fade side) without needing a new feature.

## Stop & first target — REUSE the Phase-1 helpers (cite exactly)

The plugin does **NOT** add new stop/target math. It emits hints that the risk agent's existing
Phase-1-aware planners consume:

### Stop = Level-2 beyond the extreme
Two equivalent, both-acceptable wirings — pick **(A)** as the default for self-containment, document (B):

- **(A) Strategy emits `stop_px` directly (default).** Compute `stop_px` as a `range_reversion_stop_buffer_bps`
  buffer **beyond the range extreme in the loss direction**: for a LONG, `range_low * (1 - buf_bps/10_000)`;
  for a SHORT, `range_high * (1 + buf_bps/10_000)`. This is byte-for-byte the Level-2 convention in
  `src/exits/stop_engine.py::_structure_stop_px(level, side, buffer_pct)` (lines 250-252) and the same
  pattern `v_reversal._stop_px` (lines 251-255) and `abrupte_ontsnapping` (lines 190-196) already use.
  Default `range_reversion_stop_buffer_bps = 10.0` (matches `abrupte_ontsnapping`'s `level_buffer_bps`).
  The risk agent then runs `exits.trade_intent_hints.apply_stop_hint(plan, signal.stop_px, …)`
  (`src/agents/hl_risk_agent.py` line 726): the hint is honoured **only when it passes the
  `min_atr_pct` floor and sits on the loss side**; a too-tight or wrong-side hint is rejected and the ATR
  plan stands. This is the failure-safe guarantee — structure can only ever WIDEN the stop, never tighten
  it (tighter → larger size, the one direction that loosens risk).

- **(B) Config-driven structural stop (documented alternative).** The `stop_engine` already supports
  anchoring its own structural stop on the range extreme via `structure_anchor=True` +
  `structure_level="extreme"` (`src/exits/stop_engine.py` lines 36-45, 225-247: `"extreme"` reads
  `range_low`/`range_high`). The current `_DEFAULT_STRUCTURE_LEVEL` is `"key"` (inner key level), so this
  is a *per-trade* intent, not a global config flip — which is exactly why (A) is preferred: it scopes the
  "beyond the EXTREME" choice to this strategy without changing the stop engine's global default for every
  other setup. Do NOT flip the global `structure_level` to `"extreme"`.

### First target = `range_mid`
- **Strategy emits `targets = [range_mid]`.** The risk agent runs
  `exits.trade_intent_hints.apply_targets_hint(plan, signal.targets, …)`
  (`src/agents/hl_risk_agent.py` line 704). Critically, `range_mid` is **already** the first entry in the
  target planner's `_STRUCTURE_TARGET_KEYS` tuple (`src/exits/target_planner.py` lines 52-58) and the
  planner already prefers "the nearest published structural level in the profit direction that clears
  `min_net_r`" (`_structural_net_target`, lines 257-303). So even with an empty `targets` hint the planner
  would aim at `range_mid` on its own; emitting it explicitly makes the intent legible and lets
  `apply_targets_hint` keep it **only when it clears the same net-of-costs floor** (it never creates a plan
  or loosens the gate — a hint nearer than `net_target_1_px` is rejected). The TP-split ladder
  (`management_profile` → `TPSplitPolicy` → `_ladder_px`) then lays the remaining rungs beyond `range_mid`.
- **Reachability / ≥1:2 framing**: because the stop is Level-2 *beyond* the extreme (a few bps past
  `range_low`/`range_high`) and the target is `range_mid` (~half the range away), the geometric R is
  naturally ≥ 2:1 for a healthy range — but DO NOT assert that arithmetically in code. Let the planner's
  `min_net_r` / `edge_vs_cost` gates decide; on a too-tight range where `range_mid` does not clear costs,
  the planner returns None and the trade is correctly skipped (failure-safe).

## Family + regimes (baked in)

- **Family**: `reversion` (shares the family heat cap with `hl_mean_reversion`). The plugin's
  `StrategyMeta.family = "reversion"` AND `src/allocator/families.py::DEFAULT_FAMILIES` gets
  `"hl_range_reversion": "reversion"` (both — meta is the declaration, the allocator table is the
  config-declared mirror, see `families.py` docstring §4.5).
- **`valid_regimes` on the meta**: `(REGIME_RANGE,)` — a range-extreme fade is a range play. (Per
  `StrategyMeta.matches`, `unknown` is not a listed regime but the allocator's `regime_rules["unknown"]`
  fallback list is what actually admits it cold-start — see registration site 4.)
- **Allocator regime rules**: add `"hl_range_reversion"` to the `"RANGE"` and `"unknown"` lists in BOTH
  `allocator_regime_rules` homes. Do **NOT** add it to `"TRENDING"` (it would fade a real trend) or
  `"VOLATILE"` (stays `[]` while `volatile_regime_mode="veto"` preempts the allocator gate — same coupling
  note the existing config block documents).

## Self-veto proof (MANDATORY check — baked in, with the test)

The entry band MUST sit strictly inside `hl_no_trade_zone`'s **allowed** zone, or the risk agent would veto
every signal the plugin emits (dead strategy). Prove it against the live defaults:

- **LONG**: plugin fires at `range_pct <= 0.20`. The veto allows LONG when `range_pct < 0.40` (mid-range)
  AND `range_pct < 0.70` (extended). `0.20 < 0.40` ✓ and `0.20 < 0.70` ✓ → **no self-veto**. The lower
  edge (`range_pct = 0.0`) is also allowed (veto has no LONG floor). Allowed.
- **SHORT**: plugin fires at `range_pct >= 0.80`. The veto allows SHORT when `range_pct > 0.60` (mid-range)
  AND `range_pct > 0.30` (extended). `0.80 > 0.60` ✓ and `0.80 > 0.30` ✓ → **no self-veto**. The upper
  edge (`range_pct = 1.0`) is allowed (veto has no SHORT ceiling). Allowed.
- **Coupling guard**: this holds for the current veto defaults (`mid 0.40/0.60`, `long_max 0.70`,
  `short_min 0.30`). If a future change pushes `no_trade_zone_mid_low` below `range_reversion_long_max`
  (or `mid_high` above `short_min`), the bands would overlap. A TDD case (below) pins this so the next
  veto-threshold edit fails loudly.

## Registration checklist (all 7 sites — exact, verified against the tree)

1. **`src/strategy/plugins/hl_range_reversion.py`** — new file. `SETUP_ID = "hl_range_reversion"`;
   `_META = StrategyMeta(setup_id=SETUP_ID, display_name="Range Reversion (extreme fade to mid)",
   family="reversion", valid_regimes=(REGIME_RANGE,), capital_pct=0.30, management_profile_key=SETUP_ID)`;
   class decorated `@register(_META)`, subclassing `BaseStrategy`, implementing `on_bar`.
2. **`src/strategy/plugins/__init__.py`** — add
   `from strategy.plugins import hl_range_reversion  # noqa: F401` (alongside the other three plugin imports).
3. **`scripts/run_hl.py` `_DEFAULT_STRATEGY_CONFIG["strategies_enabled"]`** (line ~125) — append
   `"hl_range_reversion"`.
4. **Allocator regime rules — BOTH homes, kept byte-identical** (HL-isolated config-pairing rule):
   - `scripts/run_hl.py` `_DEFAULT_RISK_CONFIG["allocator_regime_rules"]` (line ~111), and
   - `src/risk/hl_default_risk_config.py` `DEFAULT_HL_RISK_CONFIG["allocator_regime_rules"]` (line ~181).
   Add `"hl_range_reversion"` to the `"RANGE"` and `"unknown"` lists in each. Update the adjacent comments.
5. **`scripts/run_hl.py` `_DEFAULT_STRATEGY_CONFIG["management_profiles"]`** (line ~192) — add
   `"hl_range_reversion": {"stop_style": "ratchet", "tp_split": "40_40_20"}` (counter-trend → bank fast,
   matching `hl_mean_reversion`/`hl_v_reversal`).
6. **`src/allocator/families.py` `DEFAULT_FAMILIES`** (line ~20) — add `"hl_range_reversion": "reversion"`.
7. **`src/allocator/deterministic.py` `_ALL_KNOWN_SETUPS`** (line ~20) — append `"hl_range_reversion"`
   (keeps the full-active-dict + family padding shape consistent).

> The new strategy-knob defaults (`range_reversion_long_max`, `range_reversion_short_min`,
> `range_reversion_imbalance_min`, `range_reversion_stop_buffer_bps`, and any `confidence` knobs) live in
> `_DEFAULT_STRATEGY_CONFIG` in `scripts/run_hl.py` AND must be read with `config.get(..., default)`
> fallbacks in the plugin itself (so a partial config never crashes). These are **strategy-config** knobs,
> not risk-dict knobs — they belong in `_DEFAULT_STRATEGY_CONFIG` only (one home), not the dual risk dicts.

## TDD cases (write FIRST, in `tests/unit/test_hl_range_reversion.py`)

Follow the existing co-located HL test style: import `make_features` from `tests.unit.test_hl_strategies`,
a small `_config(**overrides)` helper, and a `_feed`-style bar driver (mirror
`tests/unit/test_hl_v_reversal_plugin.py` and `tests/unit/test_abrupte_ontsnapping.py`). All via
`make test-hl` / `make test-unit` — NEVER raw pytest.

**Registration / wiring**
1. `get("hl_range_reversion")` returns the new class; `get_meta(...).family == "reversion"` and
   `valid_regimes == frozenset({REGIME_RANGE})`.
2. `build_enabled({"strategies_enabled": ["hl_range_reversion"], …})` instantiates it.
3. `DEFAULT_FAMILIES["hl_range_reversion"] == "reversion"` and `"hl_range_reversion" in _ALL_KNOWN_SETUPS`.

**Entry band**
4. LONG fires at `range_pct = 0.10` (with confirmation present) → Signal, `side == Side.LONG`.
5. SHORT fires at `range_pct = 0.90` (with confirmation) → Signal, `side == Side.SHORT`.
6. No signal at `range_pct = 0.50` (mid), `0.30` (LONG shoulder, above 0.20 band), `0.70` (SHORT shoulder).
7. Boundary: `range_pct == range_reversion_long_max (0.20)` LONG fires; `== range_reversion_short_min (0.80)`
   SHORT fires (assert the inclusive `<=` / `>=`).

**Confirmation gate (falling-knife)**
8. LONG with `l2_imbalance = +0.20` (buyers stepping in) → fires; with `l2_imbalance = -0.20` (still
   selling) → None. Symmetric SHORT pair.
9. LONG with `l2_imbalance` at exactly `+imbalance_min (0.10)` → None (strict `>`); just above → fires
   (assert the strictness chosen — mirror `v_reversal`'s `<=`/`>=` convention).
10. `l2_imbalance` absent (None) → None (no confirmation possible).

**Warmup / lockout / failure-safe**
11. `range_pct` is None (warmup) → None.
12. `range_low`/`range_high` None → None (cannot build the stop hint).
13. `RegimeFilter.volatility_lockout` true (e.g. `atr_1m` huge) → None, checked FIRST (does not touch state).
14. `on_bar` never raises on a degenerate snapshot (e.g. `range_low == range_high`, or missing `mark_px`).

**Stop & target hints (the Phase-1 reuse)**
15. LONG emits `stop_px` strictly below `range_low` by ~`stop_buffer_bps` (and SHORT strictly above
    `range_high`); assert the buffer direction and magnitude match `_structure_stop_px` /
    `v_reversal._stop_px`.
16. Emits `targets` whose first element equals `range_mid`.
17. **End-to-end through the risk planner** (mirror `test_hl_v_reversal_stop_hint.py` if it drives the
    planner): given a valid stop hint wider than the `min_atr_pct` floor, `apply_stop_hint` returns a plan
    with `basis == BASIS_STRATEGY_HINT` and `stop_px == range_low ± buffer`; given a hint *tighter* than
    the floor, the ATR plan stands (`basis != strategy_hint`) — proving structure can never tighten/size-up.

**Self-veto proof**
18. For a fired LONG at `range_pct = 0.10`, `hl_no_trade_zone.no_trade_zone_reason(Side.LONG, …)` with the
    default veto config returns **None** (entry is in the allowed zone). Symmetric SHORT at `0.90`.
19. Regression pin: with the default `no_trade_zone_*` thresholds, assert
    `range_reversion_long_max < no_trade_zone_mid_low` and
    `range_reversion_short_min > no_trade_zone_mid_high` (fails loudly if a future veto edit overlaps).

**Mandatory gate**: `make test` (full unit+integration) must pass — it is the only gate that runs the
integration e2e `tests/integration/test_hl_unified_pipeline_e2e.py`, which builds the enabled strategy set
end-to-end. Also `make test-hl`, `make test-unit`, `make lint`.

## Key risks / open decisions

- **Falling-knife risk** — the L2-imbalance gate is the conservative default; the rejection-close gate is a
  documented follow-up (needs an intrabar feature). Tune `range_reversion_imbalance_min` and the band
  edges against the Phase-1 soak before loosening anything.
- **`reversion` family heat** — `hl_range_reversion` shares the 2.0R family cap with `hl_mean_reversion`.
  In a RANGE regime the allocator floor currently lists only `hl_mean_reversion`; adding
  `hl_range_reversion` puts two `reversion`-family setups in contention for the same family heat. Confirm
  the `allocator_max_family_heat_R` cap is not starved (interacts with the Phase-3 heat-coherence work);
  the `allocator_max_concurrent_strategies = 4` cap leaves room.
- **No tightening, ever** — every new structural branch falls back to the ATR/arithmetic path on missing
  range levels or warmup (range levels are all None until `range_min_bars`), and the stop hint is honoured
  only when it WIDENS past the `min_atr_pct` floor. This is enforced by `apply_stop_hint`, not re-derived
  here — but the TDD case (17) pins it.
- **Strictly HL-isolated** — only the 7 sites above plus the new plugin/test files. No `src/contracts/`
  imports, no Polymarket touch, no `config.risk.*` change.
