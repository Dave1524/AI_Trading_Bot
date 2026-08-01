# Brief: De Abrupte Ontsnapping — high-vol range-breakout APA plugin (Snag #48)
**Spec:** N/A (DoopieCash APA / North Star M1 plugin)  **Date:** 2026-06-16

> **HARD DEPENDENCY:** ships on top of `hl-structural-range-volume-features.md`. That
> brief surfaces `range_high`, `range_low`, `range_pct`, and `rel_volume_1m` in the
> feature snapshot — this strategy reads them. **Implement the feature brief FIRST**;
> until those keys exist this plugin can only return None.

## What this is (and how it differs from `hl_breakout`)
DoopieCash "Abrupte Ontsnapping" = an **abrupt, high-volume break of a range level**,
entered **on the rejection / retest of the broken level** (the book's "void" retest) —
NOT chased at the break. This is distinct from the existing `hl_breakout`, which is an
**ATR-compression → expansion** play with no range-level or volume concept. New plugin,
not a tweak to `hl_breakout`. Family `apa` (groups with `hl_v_reversal`); see decision.

Entry model (first-cut — **breakout-retest continuation**, the testable interpretation):
1. **Break:** within the last `lookback_bars` a 1m bar's `range_pct` exceeded 1.0 (close
   above `range_high`) — or fell below 0.0 (below `range_low`) — **on high volume**
   (`rel_volume_1m >= rel_volume_min`). Record the break side + the broken level.
2. **Retest:** price has pulled back to within `retest_band_bps` of the broken level
   (range_high from above for an up-break; range_low from below for a down-break).
3. **Rejection confirm:** the level holds — `l2_imbalance` confirms the continuation
   side (>0 for LONG, <0 for SHORT), mirroring the other plugins' direction gate.
4. **Entry** in the break direction; `stop_px` just beyond the level (level −/+ buffer),
   `rationale` set. Sizing/targets are the risk agent's job (leave `targets=[]`,
   `size=default_size`).

This is a deliberate first cut, exactly as `hl_v_reversal` shipped without its full
void/retest zone. The full DoopieCash "void retest zone" + true structural S/R levels
are a documented later enhancement — note in the module docstring, do not build now.

## Acceptance criteria (authored)
1. Returns `None` during warmup (range levels None, or `< lookback_bars` history).
2. `volatility_lockout(features)` is checked **first**; True → `None` (mandatory).
3. With range levels present and a recorded high-volume break, returns a `Signal` only
   when steps 2–4 above all hold; otherwise `None`. Never raises (fail-safe on any
   missing/None feature → `None`).
4. A break recorded with `rel_volume_1m < rel_volume_min` does **not** arm an entry
   (the "high-vol" qualifier is mandatory — that's what separates this from a drift).
5. LONG only on an up-break retest, SHORT only on a down-break retest; the `Signal.side`
   matches the break direction and the `l2_imbalance` sign.
6. Emits an enriched `Signal`: `setup_id="hl_abrupte_ontsnapping"`, `confidence` from
   config, `management_profile` resolved from config, `stop_px` set (level ± buffer),
   `rationale` set, `entry_conditions` populated (M2.3 diagnostic, like `breakout.py`).
7. Registered via `@register` and built by `build_enabled` when its setup_id is in
   `strategies_enabled`. The kernel (`hl_ta_agent`) needs **zero** changes.
8. Once enabled + allocator-wired, the allocator marks it active in its regime(s) (no
   `allocator_inactive` veto); it co-exists with the other strategies in the top-1
   publish (see tie-break note).

## Files to create
- **`src/strategy/plugins/abrupte_ontsnapping.py`** — `AbrupteOntsnappingStrategy(BaseStrategy)`,
  decorated `@register(_META)`. Mirror `strategy/breakout.py` + `plugins/v_reversal.py`
  structure exactly (imports, `_META`, ctor reading config knobs, `on_bar` with the
  mandatory-checks order, `entry_conditions` list, enriched `Signal`). Stateful: a small
  rolling record of the most recent qualifying break (side + level + bars-since), like
  `breakout.py`'s `deque`. Module constant `SETUP_ID = "hl_abrupte_ontsnapping"`.
  - `_META = StrategyMeta(setup_id=SETUP_ID, display_name="Abrupte Ontsnapping (APA high-vol range break + retest)",
    family="apa", valid_regimes=(REGIME_VOLATILE, REGIME_TRENDING), capital_pct=0.30,
    management_profile_key=SETUP_ID)`.
  - Config knobs (read via `config.get(...)` with defaults): `rel_volume_min` (1.8),
    `lookback_bars` (10), `retest_band_bps` (15.0), `level_buffer_bps` (10.0),
    `imbalance_min` (0.05), `confidence` (falls back to 0.65), `default_size` (1.0),
    plus the `spread_bps_lockout`/`vol_lockout_atr_bps` pass-throughs to `RegimeFilter`.
- **`tests/unit/test_abrupte_ontsnapping.py`** — see Test plan.

## Files to modify
- **`src/strategy/plugins/__init__.py`** — add
  `from strategy.plugins import abrupte_ontsnapping  # noqa: F401` (registration side effect).
- **`scripts/run_hl.py`** (`_DEFAULT_STRATEGY_CONFIG` — the SOLE strategy-config home):
  - append `"hl_abrupte_ontsnapping"` to `strategies_enabled`;
  - add the strategy knobs above (only those that differ from shared defaults);
  - add `"hl_abrupte_ontsnapping": {"stop_style": "ratchet", "tp_split": "40_40_20"}`
    to `management_profiles` (bank-fast, like `hl_breakout`).
- **Allocator wiring (4 edits, the `hl_v_reversal` precedent) — required because
  `allocator_enabled=True` gates the active set; without this the strategy emits but is
  vetoed `allocator_inactive`:**
  - `src/allocator/deterministic.py` — add `"hl_abrupte_ontsnapping"` to `_ALL_KNOWN_SETUPS`.
  - `src/allocator/families.py` — add `"hl_abrupte_ontsnapping": "apa"` to `DEFAULT_FAMILIES`.
  - `allocator_regime_rules` in **BOTH** `scripts/run_hl.py` and
    `src/config/hl_default_risk_config.py` — add the setup_id under the regimes in
    `valid_regimes` it should be live in (TRENDING + `unknown`; **leave VOLATILE `[]`** —
    `volatile_regime_mode="veto"` preempts the allocator gate there, same coupling note
    the config already carries for `hl_v_reversal`).

## New interfaces
```
# src/strategy/plugins/abrupte_ontsnapping.py
SETUP_ID = "hl_abrupte_ontsnapping"
@register(_META) AbrupteOntsnappingStrategy(BaseStrategy)
  .on_bar(features: dict) -> Signal | None      # never raises
```
No new Redis keys, no API, no kernel change — the registry seam carries it.

## Test plan
`make test-hl` then `make test-unit` then `make lint` (PYTHONPATH via Makefile).
- **`tests/unit/test_abrupte_ontsnapping.py`** (mirror `test_hl_strategy_*` / breakout tests):
  - warmup → None (no range levels; insufficient history).
  - volatility lockout True → None.
  - happy path LONG: feed a high-vol up-break (`range_pct>1`, `rel_volume_1m>=min`) then
    a retest bar near `range_high` with positive `l2_imbalance` → LONG `Signal` with
    `stop_px < range_high`, correct `setup_id`, `management_profile`, `entry_conditions`.
  - happy path SHORT (mirror, down-break).
  - **low-volume break** (`rel_volume_1m < min`) → never arms → None (AC #4).
  - no break in `lookback_bars` → None; retest without prior break → None.
  - fail-safe: any None feature (range_high/imbalance/rel_volume) → None, no raise.
  - registry: `get("hl_abrupte_ontsnapping")` resolves; `build_enabled` includes it when
    in `strategies_enabled`.
- **Regression:** grep for any registry-count assertion that 1 new strategy bumps
  (`grep -rn "len(_REGISTRY)\|list_registered()\|test_registry_count" tests/`) and update
  the expected count if present (the M3.0 precedent broke exactly this).

## Do not touch
- The feature engine (`src/features/`) — this brief CONSUMES the new features; it does
  not add them (that's the dependency brief). If a needed key is missing, the dependency
  brief is incomplete — flag it, do not patch the engine here.
- `hl_v_reversal`, `hl_breakout`, the other strategies, `_select_top_signal`, the
  no-trade-zone veto, `hl_risk_agent` (beyond the allocator-rules config edit).
- #47 diagnosis and #49 (De Onderbreking).
- Polymarket code, `contracts/`. HL/`domain`-only.

## Pre-conditions / notes
- **Decisions to confirm (defaults chosen):** (a) `family="apa"` groups the DoopieCash
  setups with `hl_v_reversal`; `family="breakout"` is defensible for correlation-heat
  (it IS a directional breakout bet, correlated with `hl_breakout`) — pick `apa` unless
  Dave prefers heat-correlation grouping. (b) **Enabled in paper by default** (matches
  the `hl_v_reversal` precedent; paper is where first-cut strategies earn trust). If
  Dave wants observe-emission-first, register it but leave it OUT of `strategies_enabled`
  and the allocator rules.
- **Tie-break interaction (cross-ref Snag #47):** at the shared 0.65 confidence,
  `hl_abrupte_ontsnapping` ('a') sorts FIRST alphabetically → it WINS the top-1 publish
  over every co-firing strategy. That is the inverse of v_reversal's problem and may
  over-suppress `trend_continuation`. Note it; the systemic fix lives in #47, not here.
- `RegimeFilter` gates: `volatility_lockout`, `is_trend`/`is_range` use `adx_1m` as the
  ADX proxy (`adx_15m` not computed — known HL-PR-06 gap). The strategy's own structural
  guard (high-vol break + retest) is the primary filter; the regime meta is advisory
  allocator metadata (the TA agent does not regime-gate emission).
- `Signal.targets` left empty → the risk agent's target planner runs (its M1 trade-intent
  hints prefer strategy-supplied stops/targets when present; `stop_px` IS supplied here).
