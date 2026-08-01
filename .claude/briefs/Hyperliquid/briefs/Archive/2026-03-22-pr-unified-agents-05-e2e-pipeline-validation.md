# Brief: Unified Agents Phase 5 — HL multi-agent E2E validation + MarketDataCollector removal
**Spec:** N/A (Unified Agents Roadmap Phase 5 — `Docs/PR-Unified-Agents-01` / `Docs/PR-Unified-Agents-02` “Later Phases”)  **Date:** 2026-03-22

## Acceptance criteria

1. **Integration test (fakeredis, no live WS):** One HL paper trade flows through the decomposed chain:
   - Seed `hl:features:{symbol}:latest` with JSON sufficient for sizing + `PaperSim` (mark/oracle/ATR/L2-backed fields as needed).
   - Publish a `strategy.base.Signal` to `hl:signals:{symbol}` via `publish_signal()`.
   - Run `HLRiskAgent._initialize()` + `run_cycle()` → assert a new entry exists on `hl:risk_approved:{symbol}`.
   - Run `HLExecutorAgent._initialize()` + `run_cycle()` → assert at least one `hl:trade_log:*` hash exists with expected symbol / filled state.
2. **`MarketDataCollector` removed:** Delete `src/market_data/collector.py`; no remaining imports. Raw-writer staleness tests that depended on the collector are dropped or replaced by `HLDataPipelineAgent` staleness coverage in `tests/unit/test_hl_data_pipeline.py` (pipeline semantics: `_on_ws_event` updates time, `_check_staleness` writes Redis).
3. **Comment / registry cleanup:** Update `src/features/online.py` module comment if it references the removed collector; remove `MarketDataCollector` from `memory/interfaces.md` in finish phase.
4. **Track boundaries:** New test file under `tests/integration/` follows HL patterns — no `contracts` imports.
5. **Tests:** `make test` and `make lint` green.

## Files to modify

- `tests/unit/test_hl_raw_writer.py` — remove collector-based staleness tests; drop unused imports if any.
- `tests/unit/test_hl_data_pipeline.py` — add test: stale flag then WS event + `_check_staleness` clears to `"0"` (replaces collector “recovery” behavior).
- `src/features/online.py` — docstring/comment only if it names `MarketDataCollector`.

## Files to create

- `tests/integration/test_hl_unified_pipeline_e2e.py` — fully decomposed signal → risk → executor path.

## Files to delete

- `src/market_data/collector.py`

## New interfaces

None.

## Test plan

- `make test-hl` during development; gate with `make test`.
- New integration test is self-contained (fakeredis + direct `_initialize` / `run_cycle` — no blocking `start()` loops).

## Do not touch

- Polymarket agents, `run_agent.py` behavior, `run_hl.py` CLI (Phase 6 scope).
- Historical rows in DOC-004 log (append only).

## Pre-conditions / notes

- Phase 5 in roadmap: “End-to-end validation: HL paper trades flowing through multi-agent pipeline. Integration tests. `MarketDataCollector` deleted.”
