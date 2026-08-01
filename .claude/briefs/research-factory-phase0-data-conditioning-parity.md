# Brief: Research Factory Phase 0 — data conditioning (S0) + shared feature/parity contract

**Date:** 2026-06-25   **Spec:** `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md`
**Verify:** `make test-hl` (working gate) — `make test` + `make lint` must stay green before finish

> **Epic:** RESEARCH-001 Meta-Labeling Research Factory. **THIS BRIEF = Phase 0 (Foundation)**:
> the two things every later stage depends on — a clean event store (S0) and a proven
> live≡research feature-parity contract. NO model, NO sampling change, NO sizing here. The
> meta-label spike (Phase Spike) and dollar/imbalance bars (Phase 1) are separate briefs that
> build on this. Do not pull them forward.

## Why (the binding constraints, confirmed this session — do not re-derive)

1. **Train-serve skew is the #1 way ML trading systems fail.** Anything we train in the
   research stack is invalid live unless features are computed identically. So before any
   model, we must *prove* the research feature builder produces the same snapshots as the
   live `OnlineFeatureEngine`.
2. **The archive candle stream is contaminated.** The live WS feed writes repeated
   in-progress 1m candle records at the same `exchange_ts` (the flood; see DOC-004 / memory
   `project-hl-candle-pipeline-and-docker-deploy`). The RawWriter persists every one. Trades
   are trade-id-deduped already; candles are NOT. Non-deduped candles = non-IID, double-
   counted samples → the spec's S0 uniqueness gate must collapse them to last-wins.
3. **Reuse, don't rebuild.** The pure feature primitives already exist in `src/features/`
   (`ta.py`, `microstructure.py`, `range_levels.py`) and the streaming `OnlineFeatureEngine`
   orchestrates them. Phase 0 promotes those primitives to the single source of truth and
   wraps a batch research path around them — it must NOT change live engine behaviour.

## Acceptance criteria

1. **New research-only package `src/research/`** — never imported by the live bot/engine
   (enforce with a test that asserts no `src/agents`, `src/executor`, `scripts/run_hl.py`
   imports `research`). Research deps (if any added now) live in `requirements-research.txt`.
2. **S0 conditioning — `CleanCandleSource`** (or a conditioning wrapper over
   `ArchiveDataSource`): collapses repeated same-`exchange_ts` **candle** records to the
   last write (close-time value), preserving strict ascending order; trades/L2/OI pass
   through untouched (already deduped). Deterministic. Yields the same `Candle|L2Book|OI`
   union as `ArchiveDataSource` so it drops into `PipelineBacktester` unchanged.
3. **Research feature builder — `ResearchFeatureBuilder`** that, given a clean event stream,
   produces a per-bar feature snapshot **using the same `src/features/*` primitives** the
   live engine uses. Baseline = time bars (1m) for parity (dollar/imbalance bars are Phase 1).
4. **Parity gate — the headline.** An automated test replays a shared fixture event stream
   through BOTH the live `OnlineFeatureEngine` and `ResearchFeatureBuilder` and asserts the
   bar-close snapshots are **identical** (same keys, same values within float tolerance) for
   the feature set both compute (TA + microstructure + macro). This is the train-serve-skew
   guard the whole epic rests on. Any divergence is a Phase-0 failure, not a tolerance to
   widen.
5. **S0 correctness proven:** a fixture with N duplicate in-progress candle records at one
   `exchange_ts` (varying OHLCV, last = the close) yields exactly ONE candle (the last) from
   `CleanCandleSource`; counts and ordering asserted.
6. **No live-path change.** `OnlineFeatureEngine` behaviour is byte-identical (extract pure
   helpers if needed, but the live snapshot output must not change — the existing HL suite
   stays green). No `contracts` import, no Polymarket/shared-config edit, no
   `strategies_enabled`/allocator/live-config touch. All research artifacts under
   `data/research/`; tests use `tmp_path`/`:memory:`; canonical `data/hl_trading.db` untouched.
7. **Gate green:** `make test-hl` passes (new tests included — name new test files
   `test_hl_*` so the `-k "test_hl"` gate collects them); `make test` + `make lint` stay green.

## Files to create

- `src/research/__init__.py`
- `src/research/clean_candle_source.py` — `CleanCandleSource` (S0 candle dedup wrapper).
- `src/research/feature_builder.py` — `ResearchFeatureBuilder` (batch features via the shared
  `src/features/*` primitives; time-bar baseline).
- `requirements-research.txt` — research-only deps (seed it; ML libs added in later phases).
- `tests/unit/test_hl_research_clean_candle_source.py` — S0 dedup + ordering + determinism.
- `tests/unit/test_hl_research_feature_parity.py` — the live≡research parity gate (the headline).
- `tests/unit/test_hl_research_isolation.py` — asserts the live path never imports `research`.

## Files to modify (only if parity requires a behaviour-preserving extraction)

- `src/features/*` — ONLY to extract an already-pure helper so both engine and builder call
  it. No behaviour change; the existing feature tests must stay green unchanged.

## Test plan (`make test-hl`)

- **S0 dedup:** fixture with 5 in-progress candle records at one ts (last carries the final
  close) → `CleanCandleSource` yields 1 candle == the last; multi-ts stream stays ascending.
- **S0 pass-through:** trades/L2/OI are untouched and still interleave in ts order.
- **Parity (headline):** a fixture stream (candles + L2 + OI) through the live engine vs the
  research builder → identical bar-close snapshots (assert per-key equality within 1e-9 for
  the shared feature set: atr/ema/adx/bb/vwap/range + l2_imbalance/spread + funding/oi).
- **Isolation:** importing `src.agents.*` / `scripts.run_hl` does not import `research`
  (static import-graph assertion or a guarded importlib check).
- **Determinism:** same fixture → identical research snapshots across two builds.

## Out of scope / do not touch (later phases)

- **No model / meta-labeler** (Phase Spike). **No dollar/imbalance bars** (Phase 1). **No
  sizing, no experiment registry, no DSR/GARCH/VPIN** (Phases 2–3).
- **No live-path / engine behaviour change**; no `requirements.txt` (live) edit — research
  deps go in `requirements-research.txt` only.
- **No `contracts` import; no Polymarket/shared change.**

## Notes / preconditions (confirmed this session)

- `ArchiveDataSource` (shipped this session) yields `Candle|L2Book|OI` in strict ascending
  `exchange_ts`; `CleanCandleSource` wraps/extends it — reuse, don't fork the replay.
- The live `OnlineFeatureEngine` writes the canonical snapshot via `get_snapshot`; the
  parity test compares against THAT (the live source of truth). `_snapshot_for` overrides
  only mark/oracle/ts — the builder must match the engine's raw `get_snapshot` for the
  parity-checked keys.
- Trades carry aggressor `side` (needed later for VPIN/imbalance bars) — Phase 0 just passes
  them through; do not consume yet.
- Memory note: `make test-hl -k` only collects `test_hl_*`-named files — name new tests
  accordingly so the gate includes them.
