# Cleanup 01 — Phase 5 follow-up: delete `MarketDataCollector` and shore up pipeline staleness test

**Spec:** Unified Agents Roadmap Phase 5 (continuation of c459542) **Date:** 2026-05-19  **Effort:** small

## Context

DOC-004's row "PR-Unified-Agents-05 — HL E2E + collector removal" already records this exact
work, but it was split off the venue-routing commit (c459542) and never landed. The working
tree has the deletion + replacement test ready; this brief just closes the loop.

`MarketDataCollector` was the legacy WS ingestion façade; `HLDataPipelineAgent` (Phase 2)
fully replaced it. The collector's two staleness tests in `test_hl_raw_writer.py` are now
dead code — they import from the deleted module. A replacement test on the pipeline
(`test_staleness_clears_after_fresh_ws_event`) was added in its place.

## Acceptance criteria

1. `src/market_data/collector.py` is removed from the tree.
2. `src/features/online.py` module docstring no longer mentions `MarketDataCollector`.
3. `tests/unit/test_hl_raw_writer.py` drops `test_staleness_flag_set` and
   `test_fix_trading_halted_data_stale_collector_recovery` (both import the deleted module).
4. `tests/unit/test_hl_data_pipeline.py` adds `test_staleness_clears_after_fresh_ws_event`
   — `HLDataPipelineAgent` flips `system:data_stale` to `"0"` after an `_on_ws_event` +
   `_check_staleness` cycle.
5. `make test-hl` clean; `make test` clean; `make lint` clean.
6. `rg "MarketDataCollector|market_data.collector" src/ tests/` returns no hits.

## Files in scope

- **Delete:** `src/market_data/collector.py`
- **Modify:** `src/features/online.py` (docstring only, 1 line)
- **Modify:** `tests/unit/test_hl_data_pipeline.py` (add 1 test)
- **Modify:** `tests/unit/test_hl_raw_writer.py` (drop 2 collector tests + `import time`)

## Leave untouched

- `src/agents/hl_data_pipeline.py` — already owns staleness; no change needed.
- All other pending working-tree files (HL executor cold-start, HL operator tooling,
  HL terminal banner enrichment, frontend Zod schemas, CLAUDE.md, workflow commands).
- Old archived brief at `.claude/briefs/Hyperliquid/briefs/Archive/` — historical record.

## Tests

```
make lint
make test-hl
make test
```

## Commit

```
refactor(hl): remove MarketDataCollector — superseded by HLDataPipelineAgent

Phase 5 follow-up that was prepared with c459542 but split off the venue-routing
commit. HLDataPipelineAgent (Phase 2) is the only WS ingestion path now.
Replaces the collector's staleness tests with an equivalent
HLDataPipelineAgent test (test_staleness_clears_after_fresh_ws_event).
```

Stage files by name. No `--no-verify`. No `git add -A`.
