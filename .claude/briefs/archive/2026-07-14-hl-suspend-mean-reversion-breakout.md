# Brief: Suspend hl_mean_reversion + remove hl_breakout from the live book (B3 + B8a)
**Date:** 2026-07-14   **Verify:** `make test-hl` + `make test-unit` + `make lint`
**Track:** HL — live-track config (`scripts/run_hl.py`, `src/risk/hl_default_risk_config.py`).
**Isolation:** branch. **Slug:** hl-suspend-mean-reversion-breakout
**Decision context:** 2026-07-12 deep-research report §3 B3 (kill-list #1) + B8a. Config-only; code retained.

## Why (one paragraph)
`hl_mean_reversion` (1m) is the active bleeder: live N=188, net **−$1,419**, PF **0.59**, −$1,371 in July
alone ($1,269 fees on −$151 gross). It has no 1d migration path (its own always-on `vol_cap_bps=100`
vetoes 100% of daily bars, whose real ATR runs 171–847 bps). Since the 06-27 collapse it became the sole
trader once the HTF book was starved (now fixed by B1/PR #42). Suspending it stops the only active bleed
the day it lands; the code is retained for a future RESEARCH-001 meta-label SKIP re-entry. `hl_breakout`
is separately dead config — already allocator-inactive everywhere (WI-5, 2026-06-29) yet still sitting in
`strategies_enabled`, spending TA compute to generate signals the allocator always vetoes.

## Acceptance criteria (WHAT, not HOW)
1. `hl_mean_reversion` is **not active in any regime** the live allocator can select (RANGE, unknown/
   cold-start) — removed from `allocator_regime_rules` — and no longer in `strategies_enabled`.
2. `hl_breakout` is removed from `strategies_enabled` (it was already absent from `allocator_regime_rules`).
3. **The validated book is untouched:** `hl_range_reversion` still serves RANGE; `hl_range_reversion` /
   `hl_v_reversal` / `hl_ewmac` still serve unknown; TRENDING (v_reversal + ewmac) unchanged.
4. **Contract pinned by test** (mirrors `test_hl_breakout_dormant_allocator.py`): a config-level guard
   asserts `hl_mean_reversion` is in no `allocator_regime_rules` list, and `compute_allocation` on the
   live `DEFAULT_HL_RISK_CONFIG` returns it inactive in RANGE and unknown — so a future re-enable is a
   conscious, test-breaking decision, not silent drift.
5. **Track hygiene:** `make test-hl` + `make test-unit` + `make lint` green; code for both strategies
   retained; no deploy.

## Out of scope
- No strategy-code deletion (retain `mean_reversion.py` / `breakout.py` for meta-label re-entry).
- No allocator-logic change; no deploy; no threshold changes.
