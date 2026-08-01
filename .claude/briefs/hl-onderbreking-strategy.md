# Brief: De Onderbreking — trend-interruption continuation APA plugin (Snag #49)
**Spec:** N/A (DoopieCash APA / North Star M1 plugin)  **Date:** 2026-06-16  **Priority:** low

> **DEPENDS ON:** `hl-structural-range-volume-features.md` (the feature layer) **and**
> `hl-abrupte-ontsnapping-strategy.md` (Snag #48). Build #48 first: this plugin reuses
> the exact same APA-plugin scaffold (registration, allocator 4-file wiring, config
> home, test shape) — #48 establishes the pattern this one mirrors. Lowest priority of
> the three.

## What this is
DoopieCash "De Onderbreking" (the Interruption) = a **smooth directional move that
stutters mid-way** — a brief counter-move (an "inverted-V" peak in an uptrend, a small
"V" trough in a downtrend) — and then **resumes** in the original direction. The trade is
the **resumption**: enter at the apex of the interruption, continuing the trend. It is a
pullback-continuation, distinct from `hl_trend_continuation` (raw momentum) in that the
trigger is the *stutter-then-resume* shape, not steady momentum.

Entry model (first-cut — the testable interpretation):
1. **Trend context:** `is_trend(features)` (ADX) AND EMA alignment (`ema9_5m` vs
   `ema21_5m`) in the move direction — long when ema9 > ema21.
2. **Smooth impulse:** `>= impulse_candles` consecutive closes in the trend direction
   (`consecutive_in_direction`, the same primitive `v_reversal` uses) ending just before
   the interruption.
3. **Interruption (the stutter):** a brief `interrupt_candles` (1–2) counter-move — for
   an uptrend, one or two lower closes forming the inverted-V peak.
4. **Resumption:** the latest close turns back in the trend direction (steps back above
   the interruption's start, or `crosses_above` the prior local pivot), with
   `l2_imbalance` confirming the trend side.
5. **Entry** in the trend direction; `stop_px` just beyond the interruption's extreme
   (the inverted-V is the invalidation); `rationale` set; `targets=[]` (risk planner).

The structural-level features (`range_pct`/`range_mid`) MAY be used as a secondary guard
— e.g. skip entries already extended past a key level — but the primary trigger is the
close-series stutter-resume shape. Keep the first cut to the close-series pattern; note
the level-confluence refinement as a later enhancement.

## Acceptance criteria (authored)
1. Returns `None` during warmup (`< impulse_candles + interrupt_candles + 1` closes).
2. `volatility_lockout(features)` checked **first**; True → `None` (mandatory).
3. Returns a `Signal` only when trend context + smooth impulse + interruption +
   resumption (steps 1–4) all hold; else `None`. Never raises.
4. LONG only in an up-trend interruption, SHORT only in a down-trend interruption;
   `Signal.side` matches the trend direction and the `l2_imbalance` sign.
5. A move WITHOUT a counter-move stutter (pure momentum, no interruption) does **not**
   fire — that is `hl_trend_continuation`'s job, not this one (the interruption is the
   distinguishing, mandatory feature).
6. Emits an enriched `Signal`: `setup_id="hl_onderbreking"`, `confidence` from config,
   `management_profile` from config, `stop_px` set (beyond the interruption extreme),
   `rationale` + `entry_conditions` populated.
7. Registered via `@register`; built by `build_enabled` when in `strategies_enabled`;
   zero kernel change. Allocator marks it active in its regime (no `allocator_inactive`).

## Files to create
- **`src/strategy/plugins/onderbreking.py`** — `OnderbrekingStrategy(BaseStrategy)`,
  `@register(_META)`. Mirror `plugins/v_reversal.py` (close-series deque + `_detect_*`
  helper) and the #48 plugin. Module constant `SETUP_ID = "hl_onderbreking"`. Stateful
  rolling close series (`deque`), warmup guard.
  - `_META = StrategyMeta(setup_id=SETUP_ID, display_name="Onderbreking (APA trend interruption)",
    family="apa", valid_regimes=(REGIME_TRENDING,), capital_pct=0.30,
    management_profile_key=SETUP_ID)`. (TRENDING-only — it is a continuation.)
  - Config knobs: `onderbreking_impulse_candles` (3), `onderbreking_interrupt_candles`
    (2), `imbalance_min` (0.05), `confidence` (fallback 0.65), `default_size` (1.0),
    + `spread_bps_lockout`/`vol_lockout_atr_bps` pass-throughs.
- **`tests/unit/test_onderbreking.py`** — see Test plan.

## Files to modify
- **`src/strategy/plugins/__init__.py`** — add
  `from strategy.plugins import onderbreking  # noqa: F401`.
- **`scripts/run_hl.py`** (`_DEFAULT_STRATEGY_CONFIG`):
  - append `"hl_onderbreking"` to `strategies_enabled`;
  - add its knobs;
  - add `"hl_onderbreking": {"stop_style": "ratchet", "tp_split": "30_30_40"}` to
    `management_profiles` (continuation → bigger runner, like `hl_trend_continuation`).
- **Allocator wiring (same 4 edits as #48):**
  - `src/allocator/deterministic.py` → `_ALL_KNOWN_SETUPS += "hl_onderbreking"`.
  - `src/allocator/families.py` → `DEFAULT_FAMILIES["hl_onderbreking"] = "apa"`.
  - `allocator_regime_rules` in **both** `scripts/run_hl.py` and
    `src/config/hl_default_risk_config.py` → add `"hl_onderbreking"` to TRENDING +
    `unknown` (NOT VOLATILE).

## New interfaces
```
# src/strategy/plugins/onderbreking.py
SETUP_ID = "hl_onderbreking"
@register(_META) OnderbrekingStrategy(BaseStrategy)
  .on_bar(features: dict) -> Signal | None      # never raises
```

## Test plan
`make test-hl` then `make test-unit` then `make lint`.
- **`tests/unit/test_onderbreking.py`** (mirror `test_hl_*` strategy tests + v_reversal):
  - warmup → None; volatility lockout True → None.
  - happy path LONG: feed an up-impulse close series → 2-bar dip (interruption) → a
    resumption close, with ema9>ema21 and positive imbalance → LONG `Signal`, `stop_px`
    below the dip low, correct `setup_id`/profile/conditions.
  - happy path SHORT (mirror).
  - **pure momentum, no interruption** → None (AC #5 — the key discriminator vs
    `hl_trend_continuation`).
  - counter-trend (ema misaligned) → None; neutral imbalance → None.
  - fail-safe: None features → None, no raise.
  - registry/build_enabled inclusion.
- **Regression:** update any registry-count assertion (now +2 strategies total with #48;
  `grep -rn "len(_REGISTRY)\|list_registered()\|test_registry_count" tests/`).

## Do not touch
- The feature engine, `hl_trend_continuation`/`hl_v_reversal`/other strategies,
  `_select_top_signal`, the no-trade-zone veto, `hl_risk_agent` (beyond allocator config).
- #47 diagnosis and #48 (build #48 first, then this mirrors it).
- Polymarket code, `contracts/`. HL/`domain`-only.

## Pre-conditions / notes
- **Correlation caveat:** `hl_onderbreking` is a trend-continuation variant and is
  positively correlated with `hl_trend_continuation`. `family="apa"` groups it with the
  DoopieCash setups for the allocator; if portfolio heat treats `apa` as one bucket this
  is fine, but note that two TRENDING `apa`/momentum setups firing together concentrate
  directional risk — the M3.2 family-heat cap (`allocator_max_family_heat_R`) is the
  backstop.
- **Tie-break (cross-ref #47):** `hl_onderbreking` ('o') sorts between `hl_mean_reversion`
  ('m') and `hl_trend_continuation` ('t'); at equal 0.65 it beats `trend_continuation`
  and `v_reversal` but loses to `mean_reversion`/`breakout`. Systemic fix is #47's.
- Reuse `consecutive_in_direction` (`strategy/conditions.py:174`) for the impulse run and
  `Condition`/`ConditionOp.CROSSES_ABOVE` for the resumption cross — the M1 vocabulary
  already expresses this; do not hand-roll comparisons.
- First cut intentionally omits multi-timeframe (4h/15m) context confluence from the
  DoopieCash method — `OnlineFeatureEngine` exposes 1m/5m/15m TA but no 4h; note the gap.
