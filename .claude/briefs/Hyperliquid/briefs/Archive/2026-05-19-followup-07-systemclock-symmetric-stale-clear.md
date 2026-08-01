# Follow-up 07 — `SystemClock.skew_ok()` must clear `system:data_stale` on recovery

**Spec:** Remaining defect from `fix-trading-halted-data-stale.md` (2026-03-20)
**Date:** 2026-05-19  **Effort:** small  **Status:** NEEDS CODE — work not yet in tree

## Context

The 2026-03-20 diagnose brief identified two writers that set `system:data_stale="1"`
without TTL and never cleared it on recovery:

1. `MarketDataCollector._check_staleness()` — **resolved**: the collector is deleted in
   cleanup-01, and `HLDataPipelineAgent._check_staleness()` (its replacement) does flip
   `system:data_stale="0"` on recovery (proven by the new
   `test_staleness_clears_after_fresh_ws_event` test in that brief).

2. `SystemClock.skew_ok()` in `src/domain/clock.py` — **still broken**: writes `"1"` on
   skew failure, never writes `"0"` when skew returns to OK. A transient clock-skew trip
   can permanently halt the Polymarket critical path (TA agent, executor) until the
   Polymarket `PipelineAgent`'s next cycle overwrites the key, OR an operator runs
   `redis-cli SET system:data_stale 0`.

This brief is for a separate `/implement` run **after** cleanup-01 lands. It is small
but materially affects Polymarket trading: clock skew is an HL-side concern but the
halt flag is shared.

## Acceptance criteria

1. `SystemClock.skew_ok()` writes `"0"` to `system:data_stale` when `abs(offset) <= threshold`
   **only if** this `SystemClock` instance previously flipped the key to `"1"` (to avoid
   fighting `PipelineAgent` ownership). Track the latched state on the instance.

2. New regression test in `tests/unit/test_hl_clock.py` (or wherever existing
   `SystemClock` tests live — verify path first): after `skew_ok()` returns `False` then
   subsequent `True`, `redis_ops.string_get("system:data_stale") == "0"`.

3. Negative test: when `skew_ok()` returns `True` from a cold start (never flipped to
   `"1"`), the key is left untouched — do not overwrite Polymarket's `"0"` write.

4. `make test-hl` clean; `make test` clean; `make lint` clean.

5. Update `Docs/DOC-010-Snag_List.md` snag #39 (or add a new resolved row) noting the
   symmetric clear; no new snag should be opened.

## Files in scope (proposed — verify first)

- `src/domain/clock.py` — add `_set_stale_by_us: bool` instance field; symmetric clear.
- `tests/unit/test_hl_clock.py` (or `tests/unit/test_clock.py`) — new test(s).
- `Docs/DOC-010-Snag_List.md` — snag update.

## Leave untouched

- `HLDataPipelineAgent` — already clears the flag correctly on recovery (post-cleanup-01).
- `Polymarket PipelineAgent` — sole owner of TTL-protected writes; do not change its
  semantics.

## Tests

```
make lint
make test-hl
make test
```

## Commit (proposed)

```
fix(domain): SystemClock.skew_ok clears system:data_stale on recovery

Previously, a single clock-skew trip latched the shared halt flag indefinitely
because the writer never set "0" when offset returned to acceptable. Track the
"we set this" state on the instance so we only clear what we set — leaves
PipelineAgent's authoritative writes alone.

Closes fix-trading-halted-data-stale.md (collector half resolved by cleanup-01;
clock half by this commit).
```

## Notes

- This is the last open item from the 2026-03-20 diagnose; once it lands, both
  `fix-trading-halted-data-stale.md` and `fix-hl-terminal-halted-stale-signals.md`
  are fully closed.
- Consider whether to also TTL the `"1"` writes (5–10× skew window) as belt-and-braces
  — out of scope here unless the user wants it.
