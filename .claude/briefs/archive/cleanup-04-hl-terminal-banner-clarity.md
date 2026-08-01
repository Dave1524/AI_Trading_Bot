# Cleanup 04 — HL terminal banners: enrich kill reason + split stale features vs stale signal

**Spec:** Closes `fix-hl-terminal-halted-stale-signals.md` and `fix-hl-terminal-banners-persist-operational.md`
**Date:** 2026-05-19  **Effort:** small

## Context

Both un-archived `fix-hl-terminal-*.md` diagnose briefs surfaced the same operator UX
problem: when `HLExecutorAgent` latches `hl:kill_switch` with the generic literal
`"circuit_breaker_tripped"`, the dashboard's halt banner says
`circuit_breaker_tripped` with no clue *why* — but `hl:circuit_breaker:state.trip_reason`
already holds `consecutive_rejects` / slippage / ws-disconnects.

A second, related UX bug: when `hl:features:{symbol}:latest` is fresh but the last entry
on `hl:signals:{symbol}` is just old (no new setup fired), the dashboard tells the
operator to "confirm the feature feed is updating" — which is wrong. There's nothing
wrong with the feed; no strategy simply matched.

The working tree has the fix and 3 regression tests ready. This brief lands them and
archives both diagnose briefs.

## Acceptance criteria

1. `src/dashboard_api/routes/hyperliquid.py`:
   - New private helper `_hl_halt_warning(kill_switch, kill_reason, stale, circuit_breaker)`
     returning the previous text by default; when `kill_reason == "circuit_breaker_tripped"`
     and `circuit_breaker["trip_reason"]` is non-empty, appends `" ({trip_reason})"`.
   - `_system_status` calls the helper instead of inlining the warning string.
   - `_terminal_hints` emits a new `stale_features` hint when `feedLatencyMs > HL_FEATURE_STALE_MS`.
   - The existing `stale_signal` hint message is reworded to mention `hl:signals` and to
     not blame the feature feed when features are fresh.

2. `tests/unit/test_hl_dashboard_api.py` adds three regression tests:
   - `test_fix_hl_terminal_halted_stale_signals_cb_detail_in_warning` — kill_reason
     `"circuit_breaker_tripped"` + CB trip_reason `"consecutive_rejects"` → bootstrap
     `systemStatus.warning` contains both strings.
   - `test_hl_bootstrap_stale_signal_hint_clarifies_hl_signals_when_features_fresh` —
     fresh features + 250s-old signal → `terminalHints` includes `stale_signal` (mentions
     `hl:signals`), does **not** include `stale_features`, message must not say
     "feature feed is updating".
   - `test_hl_bootstrap_stale_features_hint_when_feature_snapshot_aged` — `hl:features`
     200s stale + fresh signal → `terminalHints` includes `stale_features` with
     `feedLatencyMs ~ 200_000`.

3. `make test-hl` clean; `make test` clean; `make lint` clean.

4. After the commit lands, archive the two diagnose briefs:
   - `mv .claude/briefs/fix-hl-terminal-halted-stale-signals.md .claude/briefs/Hyperliquid/briefs/Archive/2026-05-19-fix-hl-terminal-halted-stale-signals.md`
   - `mv .claude/briefs/fix-hl-terminal-banners-persist-operational.md .claude/briefs/Hyperliquid/briefs/Archive/2026-05-19-fix-hl-terminal-banners-persist-operational.md`
   (A pre-existing copy of the second one is already under `Hyperliquid/briefs/Archive/`
   from the 2026-03-22 diagnose run; safe to overwrite or add date prefix per repo norm.)

## Files in scope

- `src/dashboard_api/routes/hyperliquid.py` (~48 lines diff)
- `tests/unit/test_hl_dashboard_api.py` (~144 lines added — 3 tests + fixtures)

## Leave untouched

- `HLExecutorAgent.kill_switch.activate("circuit_breaker_tripped")` call site — kill
  reason intentionally stays generic in Redis; enrichment happens at the dashboard
  read path so all callers benefit without per-trip plumbing.
- `frontend/views/HyperliquidTerminalView.tsx` — already renders both hints
  generically (the diff there is part of the frontend Zod cleanup, not this one).
- All other pending diffs in the working tree.

## Tests

```
make lint
make test-hl
make test
# Optional manual UAT after the commit:
# curl -s http://localhost:8000/api/hl/bootstrap?symbol=BTC | jq '.systemStatus.warning, .terminalHints'
```

## Commit

```
feat(hl-ui): enrich halt banner with circuit-breaker trip_reason; split stale-features hint

- dashboard_api/routes/hyperliquid: _hl_halt_warning appends CB trip_reason when the
  executor's generic kill_reason is "circuit_breaker_tripped", so operators see
  "consecutive_rejects" / slippage / ws_disconnects instead of just the kill literal.
- _terminal_hints emits a new "stale_features" hint when feedLatencyMs > HL_FEATURE_STALE_MS,
  and the existing "stale_signal" message no longer blames the feature feed when
  hl:features is fresh — distinguishes "no setup fired" from "feed is dead".

Closes fix-hl-terminal-halted-stale-signals.md and fix-hl-terminal-banners-persist-operational.md.
```
