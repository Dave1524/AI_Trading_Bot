# Pull Request: Unified Agents — Phase 3 — HL TA Agent Extraction

**Branch:** `feature/unified-agents-03-hl-ta-extraction`  
**Target:** `master`  
**Status:** Draft  
**References:** `Docs/Unified-Agents-Roadmap.md`, `Docs/PR-Unified-Agents-02-HL-Data-Pipeline.md`, `Docs/PR-Unified-Agents-01-Config-and-Abstractions.md`

---

## Summary

This PR extracts **technical analysis and strategy evaluation** from the `HLTradingAgent` monolith into a standalone `HLTAAgent` that extends `BaseAgent`, and adds **Mode C** on the monolith: poll `hl:signals:{symbol}` on a 1s cadence, run sizing, pre-trade validation, and OMS—without instantiating strategies inside the monolith. It introduces `HLSignalSource` (`SignalSource` Protocol) for incremental reads of the signal streams, extends `publish_signal()` with a backward-compatible `price` field, and wires `scripts/run_hl.py` with `--use-ta-agent` (implies `--use-pipeline`).

**Default deployments:** Mode A (`use_pipeline=False`, `use_ta_agent=False`) and Mode B (`use_pipeline=True`, `use_ta_agent=False`) are unchanged.

---

## Motivation

- TA logic was embedded in the monolith, making it hard to monitor, test, or scale independently.
- Unified agents roadmap requires a clear seam: strategies publish signals; risk/execution consume them.
- Phase 4 can attach a dedicated risk agent without further splitting strategy code from the monolith.

---

## Architectural Decisions

| # | Decision | Rationale |
|---|----------|-----------|
| 1 | `HLTAAgent` extends `BaseAgent` | Heartbeat (`system:health:hl_ta`), lifecycle, and operational consistency with other agents. |
| 2 | 1s polling + `updated_ts_ms` change detection | Responsive to new feature snapshots without coupling TA to pipeline pub/sub; cheap vs full strategy eval every bar. |
| 3 | No `compute_size()` in TA agent | Sizing stays with risk/consumer (Mode C monolith today; HL Risk agent in Phase 4). |
| 4 | Stateful strategies in TA agent | Same instances across cycles (`BreakoutStrategy._atr_history`, `RegimeFilter` state). |
| 5 | Mode C polls `hl:signals:{symbol}` | Decouples execution from bar-close pub/sub; TA agent is the sole writer of signals when Mode C is on. |
| 6 | `publish_signal` gains `price` | Unified consumers and `HLSignalSource` need reference price; extra stream fields are backward-compatible. |

---

## What This PR Introduces

### 1. `HLTAAgent` (`src/agents/hl_ta_agent.py`)

- Reads `hl:features:{symbol}:latest`, skips work until `updated_ts_ms` advances.
- Runs `TrendContinuationStrategy`, `MeanReversionStrategy`, `BreakoutStrategy` per symbol (instantiated once).
- Sets `signal.price` from `mark_px` / `oracle_px`; calls `publish_signal()` (placeholder `size` unchanged).
- `_get_cycle_interval_sec()` → `1.0`.

### 2. `publish_signal()` (`src/strategy/base.py`)

- Adds `"price": str(getattr(signal, "price", 0.0))` to stream fields. Does **not** add `size`.

### 3. `HLSignalSource` (`src/venues/hyperliquid/adapters.py`)

- `get_signals() -> list[UnifiedSignal]` with per-symbol last stream ID tracking.
- Helper `_exclusive_start()` for inclusive `XRANGE` semantics.

### 4. Monolith Mode C (`src/agents/hl_agent.py`)

- `use_ta_agent: bool = False`; requires `use_pipeline=True`.
- Empty `_strategies` when `use_ta_agent=True`.
- `run()`: if `use_ta_agent`, loop `await asyncio.sleep(1.0)` and `_consume_signals_and_execute(symbol)` per symbol.
- `_consume_signals_and_execute`: `stream_range` new entries, rebuild `Signal`, `compute_size`, pre-trade, `OMS.submit` (no L2 snapshot).

### 5. `scripts/run_hl.py`

- `--use-ta-agent` sets `use_pipeline=True`, starts `HLTAAgent` in a daemon thread, passes `use_ta_agent` into `HLTradingAgent`.

---

## What Moves Out vs What Stays

| Moves to `HLTAAgent` | Stays in monolith |
|----------------------|-------------------|
| Strategy instances + `on_bar` + `publish_signal` (Modes A/B still run strategies in-process) | Pre-trade, `compute_size`, OMS, kill switch, circuit breaker |
| Signal stream **production** when using standalone TA + Mode C | Mode A/B: monolith still runs strategies unless Mode C |

---

## Redis Interface

- No new keys.
- `hl:signals:{symbol}` stream entries gain optional field `price` (string). Existing readers ignore unknown fields.

---

## Transition Safety

| Mode | `use_pipeline` | `use_ta_agent` | Behavior |
|------|----------------|----------------|----------|
| A | False | False | WS + features + strategies in monolith (unchanged) |
| B | True | False | Pub/sub bar close + read features from Redis + strategies in monolith (unchanged) |
| C | True | True | Pipeline + TA agent writes signals; monolith polls signals, sizes, executes |

---

## Scope

**In scope:** TA agent, adapter, `publish_signal` extension, Mode C, CLI flag, unit tests, documentation.

**Out of scope:** Polymarket agents, `hl_data_pipeline` internals, new Redis ops, Risk/Executor extraction (Phase 4).

---

## Implementation Checklist

- [x] `HLTAAgent` + heartbeat name `hl_ta`
- [x] `publish_signal` + `price`
- [x] `HLSignalSource` + `_exclusive_start`
- [x] `HLTradingAgent` Mode C + validation `use_ta_agent` ⇒ `use_pipeline`
- [x] `run_hl.py --use-ta-agent`
- [x] `tests/unit/test_hl_ta_agent.py`
- [x] `CLAUDE.md` source path

---

## Test Plan

Covered in `tests/unit/test_hl_ta_agent.py`: TA lifecycle, change detection, stream publish, price enrichment, no `compute_size` in TA path, multi-symbol, strategy state, cycle interval, `publish_signal` price, `HLSignalSource` protocol and incremental reads, `_exclusive_start`, Mode C constructor and consumption, track boundary (no `contracts` in `hl_ta_agent`).

---

## Later Phases

- **Phase 4:** HL Risk + Executor extraction; consumer uses `HLSignalSource` from unified wiring.
- **Phase 5:** E2E validation across modes.
- **Phase 6:** Multi-venue orchestration.

---

## Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Strategy state lost on TA agent restart | Expected; warmup mirrors today’s cold start. |
| Polling vs event-driven latency | 1s cadence + `updated_ts_ms` limits redundant work. |
| Ordering | Redis streams preserve per-symbol order. |

---

## Definition of Done

Matches brief acceptance criteria: TA agent, streams, 1s cadence, stateful strategies, no sizing in TA, `publish_signal` price, `HLSignalSource`, Mode C, CLI, backward-compatible default modes, HL tests green, docs updated.

---

## References

- `Docs/Unified-Agents-Roadmap.md`
- `Docs/PR-Unified-Agents-01-Config-and-Abstractions.md`
- `Docs/PR-Unified-Agents-02-HL-Data-Pipeline.md`
- `Docs/HL-Architecture.md`
