# Brief: hl-allocator-per-symbol-weights — fix the allocator weight-0 trap

**Isolation:** branch
**Verify:** make test-hl · **Extra gates:** make lint (backend-only, no typecheck needed)

## Problem

On mixed-regime windows (e.g. BTC=RANGE, ETH=TRENDING — observed live on the VPS
2026-07-15 13:16 UTC), a setup that is per-symbol ACTIVE gets a global weight of
**0.0**, so `HLRiskAgent` sizes it to zero and it can never fill. Live impact:
`hl_range_reversion` — the only net-positive setup in the edge-gate replay — is
structurally dead unless BOTH symbols read RANGE at the 00:00 UTC daily bar close.

## Root cause

WI-3 (audit-routes epic) made **activation** per-symbol (`active_by_symbol`,
`is_active(setup_id, symbol)`) but left **weights** portfolio-global, built only
from the dominant regime's setup set:

- `src/allocator/deterministic.py` — per-symbol loop already computes each
  symbol's normalized weights via `_normalize_and_filter(...)` but DISCARDS them
  (`sym_active_ids, _ = ...`); the published `weights` dict zeroes every setup
  outside the dominant-regime survivor set (`final_weights.get(sid, 0.0)`).
- `src/agents/hl_risk_agent.py:357` — `allocation.weight_for(setup_id)` is
  symbol-blind; size = base × weight → base × 0.0 → 0.

## Fix (mirror WI-3's pattern exactly)

1. `src/allocator/config.py` — add `weights_by_symbol: dict[str, dict[str, float]]`
   (default `{}`); extend `weight_for(setup_id, symbol=None)` with the same
   fallback chain as `is_active`: per-symbol map when symbol supplied AND present,
   else flat `weights`, else 1.0. Serialize in `to_json`; parse OPTIONALLY in
   `from_json` (malformed → `{}`, never fails the whole parse — same degradation
   as `active_by_symbol`). Floor config keeps `{}` → 1.0 everywhere.
2. `src/allocator/deterministic.py` — keep the per-symbol normalized weights the
   loop already computes and publish them as `weights_by_symbol` (all known setups
   listed explicitly, 0.0 when inactive — mirrors `active_by_symbol`'s explicit-False).
   Flat `weights` stays EXACTLY as today (back-compat for dashboard + old readers).
3. `src/agents/hl_risk_agent.py` — pass the symbol at the sizing callsite
   (`weight_for(setup_id, symbol=symbol)`); also route the `allocator_active`
   audit field per-symbol (same concept, same function).

Out of scope: the regime gate design itself (TRENDING at midnight suppressing
range_reversion is a strategy decision, separate action item), and the dashboard
`risk_contribution_service` which deliberately shows the portfolio-level weight.

## Test scenarios (TDD)

- deterministic: mixed regime {BTC: RANGE, ETH: TRENDING} → the RANGE-only setup
  is active for BTC AND `weights_by_symbol["BTC"][setup] > 0` (the regression for
  the trap); per-symbol weights sum to 1.0 over each symbol's survivors; the
  dominant symbol's map equals the flat weights; uniform regime → per-symbol maps
  match flat.
- config: round-trip preserves `weights_by_symbol`; OLD JSON without the field →
  `{}` + `weight_for(sid, symbol)` falls back to flat; malformed field degrades to
  `{}` without failing the parse; floor → 1.0 with or without symbol; per-symbol
  routing trio mirroring `test_is_active_routes_per_symbol`.
- risk agent: config with flat weight 0.0 but `weights_by_symbol["BTC"][setup]=0.5`
  and per-symbol active → approved size = base × 0.5 (proves the callsite passes
  the symbol — the exact live-bug shape, inverted).
