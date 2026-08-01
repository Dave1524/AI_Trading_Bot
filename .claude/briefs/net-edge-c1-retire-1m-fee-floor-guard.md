# Brief: C1 — Retire the 1m book + arithmetic fee-floor guard
**Date:** 2026-07-31   **Verify:** `make test-hl` + `make lint`
**Isolation:** branch   **Notion:** [C1](https://app.notion.com/p/3a58d7681ede81f1b512df64e989a94c) (Net-Edge Reset, story 257)

## Why (one paragraph, from the 07-22 root-cause map)
On a 1-minute clock the honest 12 bps round trip is ~0.6R of the risk unit — arithmetic,
not tuning. The 1m strategies are already suspended *operationally* (`hl_trend_continuation`
PAUSED 2026-06-20, `hl_mean_reversion` SUSPENDED 2026-07-14). This story makes it
**structural**: the roster loses them formally, and a parametrized regression test makes the
whole failure class — "a strategy whose stop cannot pay the toll" — impossible to re-enter
the roster silently.

## State of the world (verified, 2026-07-31 — do not re-derive)
- `DEFAULT_HL_STRATEGY_CONFIG["strategies_enabled"]` = `["hl_range_reversion", "hl_ewmac"]`
  (both `bar_interval="1d"`). Neither 1m strategy is listed; both are commented out.
- `DEFAULT_HL_RISK_CONFIG["allocator_regime_rules"]` = `TRENDING:[hl_ewmac]`,
  `RANGE:[hl_range_reversion]`, `VOLATILE:[]`, `unknown:[hl_range_reversion, hl_ewmac]`.
  Neither 1m strategy appears. Config-level absence is **already pinned** by
  `tests/unit/test_hl_mean_reversion_suspended_allocator.py` and
  `tests/unit/test_hl_breakout_dormant_allocator.py`.
- **There is only ONE config home** since HL PR-25 slice 3: `src/config/hl_runtime_defaults.py`
  composes `hl_default_strategy_config.py` + `hl_default_risk_config.py`; `scripts/run_hl.py:41-42`
  reads them. Do NOT reintroduce a mirror.
- The stop floor machinery already exists in `src/exits/stop_engine.py`:
  `min_stop_distance(entry_px, config)` returns `entry_px × max(min_atr_pct, min_stop_cost_mult × edge_vs_cost_round_trip_bps/1e4)`,
  and `_resolve_interval_config()` overlays `stop_params_by_interval[interval]` when
  `config["bar_interval"]` is set. **This is the guard's anchor — do not invent a parallel number.**
- Live floor arithmetic today (`min_stop_cost_mult=3.0`, `edge_vs_cost_round_trip_bps=12.0`):

  | interval | `min_atr_pct` | cost floor | effective floor | multiple of 12 bps |
  |---|---|---|---|---|
  | 1m  | 10 bps (`_DEFAULT_MIN_ATR_PCT`) | 36 bps | 36 bps | 3.0× |
  | 15m | 20 bps | 36 bps | 36 bps | 3.0× |
  | 1h  | 50 bps | 36 bps | 50 bps | 4.2× |
  | 4h  | 100 bps | 36 bps | 100 bps | 8.3× |
  | 1d  | 100 bps | 36 bps | 100 bps | 8.3× |

  At the C1 target multiple of **5.0×** the current 1d-only roster PASSES (8.3×) and 1m/15m/1h
  would FAIL. That is the intended behaviour: C2/C4 must *raise the 15m/1h floors* to ≥60 bps
  before a 15m/1h strategy can enter the roster — which is exactly C3's design constraint.

## Acceptance criteria
- [ ] The live roster contains **no strategy whose `StrategyMeta.bar_interval == "1m"`**, and
      no 1m strategy appears in any `allocator_regime_rules` list. Pinned by test, against the
      real config dicts (not a fixture).
- [ ] A **fee-floor guard test** exists that is **parametrized over the whole roster** — derived
      at collection time from `strategies_enabled` ∪ every setup_id in `allocator_regime_rules`,
      so a strategy added to either surface is covered automatically with zero test edits.
- [ ] The guard asserts, per roster strategy: `min_stop_distance(entry, cfg | {"bar_interval": meta.bar_interval}) / entry × 1e4 >= fee_floor_stop_mult × edge_vs_cost_round_trip_bps`,
      i.e. fee-in-R ≤ `1 / fee_floor_stop_mult`. Default `fee_floor_stop_mult = 5.0` → fee-in-R ≤ 0.20.
- [ ] `fee_floor_stop_mult` is a **config knob** in `hl_default_risk_config.py` (not a literal in
      the test), documented with its fee-in-R arithmetic.
- [ ] **Prove the guard guards**: a test that constructs a toy roster containing a strategy at a
      sub-floor interval and asserts the guard function reports a violation. (Do this by calling
      the guard's pure helper with a synthetic roster — NOT by mutating global registry state.)
- [ ] `hl_trend_continuation` / `hl_mean_reversion` config blocks in
      `hl_default_strategy_config.py` and `default_management_profiles.py` are moved under an
      explicit "ARCHIVED — 1m book retired 2026-07-31 (C1)" banner with the retirement reason,
      not silently deleted (RESEARCH-001 meta-label SKIP re-entry still references the code).
- [ ] `make test-hl` green, `make lint` green.

## Files to modify
- `src/risk/hl_default_risk_config.py` — add `"fee_floor_stop_mult": 5.0` next to
  `min_stop_cost_mult` (line ~42), with a comment stating: floor ≥ 5 × 12 bps = 60 bps →
  fee-in-R ≤ 0.20; this is the arithmetic that retired the 1m book.
- `src/strategy/hl_default_strategy_config.py` — replace the scattered PAUSED/SUSPENDED
  comments above `strategies_enabled` (lines 24-43) with a single dated **"1m book RETIRED
  2026-07-31 (C1)"** banner naming both strategies + the 0.6R toll reason. Keep the
  re-entry instructions (they now also have to clear the guard).
- `src/exits/default_management_profiles.py` — mark the `hl_trend_continuation` and
  `hl_mean_reversion` rows as archived-1m in the module docstring; leave the dict entries
  (the harness still replays historical 1m runs).
- `src/config/hl_runtime_defaults.py` — only if `fee_floor_stop_mult` needs adding to the
  passthrough key list (check line ~71's key list; add it there if that list is explicit).
- `Docs/DOC-009-Lessons_Learned.md` — one entry: "a fee-doomed timeframe is arithmetic, not a
  tuning problem; the fix is a guard derived from the runtime floor, not a remembered rule."
- `Docs/DOC-004-Development_Plan.md` — dated `[2026-07-31]` log line for the 1m retirement.
- `CLAUDE.md` — under "Critical Parameters", add `fee_floor_stop_mult: 5.0` to the HL edge-gate
  block so the number has one documented home.

## Files to create
- `src/strategy/fee_floor.py` — the pure guard logic, importable by tests **and** by any future
  startup assertion. Two functions, no I/O:
  - `roster_setup_ids(strategy_config, risk_config) -> list[str]` — `strategies_enabled` ∪
    every setup_id across `allocator_regime_rules` values, de-duplicated, sorted.
  - `stop_floor_bps(bar_interval, risk_config) -> float` — delegates to
    `exits.stop_engine.min_stop_distance(1.0, {**risk_config, "bar_interval": bar_interval})` × 1e4.
    **Delegate — do not re-implement the max().**
  - `fee_floor_violations(strategy_config, risk_config) -> list[tuple[str, str, float, float]]` —
    `(setup_id, bar_interval, floor_bps, required_bps)` for each roster strategy under the bar.
    Reads `bar_interval` from `strategy.registry.get_meta(setup_id).bar_interval`.
- `tests/unit/test_hl_fee_floor_guard.py` — the guard test:
  - `@pytest.mark.parametrize("setup_id", roster_setup_ids(DEFAULT_HL_STRATEGY_CONFIG, DEFAULT_HL_RISK_CONFIG))`
    asserting each roster strategy's `stop_floor_bps` ≥ `fee_floor_stop_mult × edge_vs_cost_round_trip_bps`.
    Parametrizing at collection time is what makes "any new strategy is automatically covered" true.
  - `test_no_1m_strategy_in_roster` — every roster setup_id's `meta.bar_interval != "1m"`.
  - `test_guard_catches_sub_floor_strategy` — call `fee_floor_violations` with a synthetic
    strategy_config whose `strategies_enabled` names a registered 1m plugin (e.g.
    `hl_funding_carry`, `bar_interval="1m"`, already registered + dormant) and assert exactly
    one violation is reported with the 36 bps floor. This proves the red path without touching
    global state.
  - `test_fee_in_r_arithmetic` — asserts `12.0 / stop_floor_bps("1d", cfg) <= 0.20`.

## Test plan
- Unit (the whole gate for this story — no live/E2E code path changes):
  1. Roster parametrized floor assertion (passes today at 1d: 100 bps ≥ 60 bps).
  2. No-1m-in-roster assertion against both real config dicts.
  3. Synthetic sub-floor roster → violation reported (the guard-guards proof).
  4. `min_stop_cost_mult` / `edge_vs_cost_round_trip_bps` are read from config, not hardcoded:
     bump `fee_floor_stop_mult` to 10.0 in a copied dict → 1d (8.3×) now violates. Pins that the
     knob is live, not decorative.
- Regression: the existing `test_hl_mean_reversion_suspended_allocator.py`,
  `test_hl_breakout_dormant_allocator.py`, `test_hl_v_reversal_parked_allocator.py` and
  `test_hl_htf_run_loop.py::test_allocator_regime_rules_exclude_pruned_both_homes` must all stay
  green — if a comment-block edit breaks one, the edit was too wide.
- Full `make test-hl` (4280 tests). ~309 files reference the two setup_ids as fixture labels;
  **do not** mass-rename them — they exercise generic per-setup plumbing, not the roster.

## Out of scope / do not touch
- Deleting `src/strategy/trend.py`, `src/strategy/mean_reversion.py`, or their
  `strategy/plugins/__init__.py` imports. They stay registered: the RESEARCH-001 meta-label SKIP
  re-entry and the historical harness replays need them, and the guard covers the roster, not the
  registry. Registered-but-dormant ≠ roster.
- Raising `stop_params_by_interval["15m"]` / `["1h"]` to clear the guard. That belongs to C2/C4,
  where the wider floor is designed (C3) rather than back-fitted to make a test go green.
- The allocator's weighting maths, the exit engine, the harness.
- Any change to `min_stop_cost_mult` (3.0) — the *entry* floor is a separate lever from the
  *roster admission* floor. Two knobs on purpose.

## Notes / preconditions
- **Verify-before-claim:** run `git status --porcelain` empty before trusting the gate; this repo
  has a test that shells out to real `git status` (`HL_CODE_REVISION` env override exists for it).
- `KNOWN_BAR_INTERVALS` (`src/market_data/candles.py:27`) is the single source of interval truth;
  `StrategyMeta.__post_init__` already validates against it. The guard reads `meta.bar_interval`
  — a derived fact, never a second declaration (same principle as PR-28).
- Track boundary: everything here is HL (`src/domain`, `src/strategy`, `src/risk`, `src/exits`).
  No `src/contracts/` import may appear.
- The guard is a *test*, not a runtime assertion, by design: a startup crash on a config typo
  would violate the failure-safe-halt rule less gracefully than a red suite pre-merge. If a
  runtime check is later wanted, `fee_floor_violations()` is already the pure function for it.
