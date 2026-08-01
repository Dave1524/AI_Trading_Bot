# Brief: Track-A net-of-fee label generation (RESEARCH-001 Spike, S2)

**Spec:** RESEARCH-001 §3 (S2), §4, §9, §10 (Spike row), §11  **Date:** 2026-06-27
**Track:** HL — research-only (`src/research/`). Gate: `make test-hl` then `make test`.
**Slug:** hl-track-a-label-generation
**Notion:** https://app.notion.com/p/38a8d7681ede81eeaf56d99a7d25904f
**Depends-on:** `research.labeling` (PR #26) — **MERGED** (`5dd0e95`). ✓

## Goal
Ship the **harness** that replays the Track-A HL archive over the `hl_trend_continuation`
primary signal and, for **every** entry signal, simulates the López de Prado triple barrier
to emit one **net-of-fee labeled row** (entry-time features + `y` + `[t0,t1]` + metadata) as
JSONL under `data/research/`. This is the **data infra for the H2 gate, not the gate**: NO
model, NO CPCV, NO sizing, NO veto (later slices). The §11 reuse map names this session's
deliverable as "the harness ... for volume".

**Out of scope:** S3 meta-labeler, CPCV, S4 sizing, VPIN/GARCH, any live-path change,
`requirements.txt` (live) edit, `data/hl_trading.db` writes, alt-bar sampling (S1).

## Key planning decisions (deviations flagged for /review)

1. **Feature source = live `OnlineFeatureEngine` snapshot, NOT `ResearchFeatureBuilder`.**
   The brief names `ResearchFeatureBuilder`, but it is **1m-only** (`PARITY_FEATURE_KEYS`,
   module docstring) and `hl_trend_continuation` keys its *direction* on `ema9_5m`/`ema21_5m`
   (5m EMAs). `ResearchFeatureBuilder` cannot supply those, so it would emit **zero** entries.
   The live `OnlineFeatureEngine` produces the full multi-timeframe snapshot via the 1m→5m
   `CandleAggregator` — it **is** the serve-time feature vector (zero train-serve skew by
   construction) and a **superset** of the parity-proven 1m keys. Using it is the correct,
   stronger choice for an as-deployed 1m-time-bar primary. (Documented as a brief/spec wording
   inconsistency; one-line swap if Dave disagrees.)

2. **Thin research harness, NOT `PipelineBacktester` reuse.** `PipelineBacktester` is a
   single-position simulator (`if self._pos is None: try_enter`) — it **skips** entries that
   fire while a position is open. Triple-barrier labeling must label **every** primary signal
   independently (overlapping windows, purged later by CPCV). The harness reuses the same pure
   functions (`OnlineFeatureEngine` → `StrategyAdapter` → `RegimeClassifier` → `compute_stop_plan`
   + `apply_stop_hint` → `compute_target_plan` + `apply_targets_hint` → `barriers_from_plans`
   → `label_triple_barrier`) but scans **every** bar.

3. **No optional veto gates** (`no_trade_zone` / `volatile` / `edge_vs_cost`). The meta-labeler
   *is* the future veto; the label population must be the as-deployed primary entries. An entry
   is skipped only when `compute_stop_plan` or `compute_target_plan` returns None (the live path
   also aborts there — VOLATILE / ATR-warmup / failed net-R expectancy screen). These gates also
   default OFF in `default_archive_config`.

4. **`max_hold_bars` (vertical barrier) = `target_plan.time_stop_sec / bar_seconds`**, floored
   to ≥1; fallback to `default_max_hold_bars` (60) when `time_stop_sec == 0`. Archive is 1m →
   TRENDING `3600s → 60` bars. `bar_seconds` from `config["bar_interval"]`.

5. **Store format = JSONL** (stdlib `json`, dependency-free). No pandas/pyarrow → the harness
   **library** stays import-light; the CLI imports only `default_archive_config` from backtest.

6. **CLI lives in `src/research/`, not `scripts/`.** The isolation test (`test_hl_research_isolation`)
   forbids `scripts/` from importing `research`. Run: `PYTHONPATH=src python -m research.generate_labels …`.

7. **≥3k dataset is DEFERRED to a real-archive run — no local archive present.** `data/raw`
   does not exist in this checkout (only one golden test fixture). The Track-A archive lives on
   the VPS (`/root/AI_Trading_Bot/data/raw`). Per brief decision-(4) + spec §12 ("sample
   sufficiency depends on harness throughput across the archive"), the harness + CLI are shipped
   and **test-verified on synthetic + tmp-archive data**; the production ≥3k run is a VPS/archive
   step. The CLI prints entries-found / rows-written / label-balance / a `≥3000?` check so Dave
   confirms throughput when pointing it at the real archive.

## Acceptance criteria (verbatim-derived from spec §3/§4/§10/§11)
- **AC1 (S2 label):** For each `hl_trend_continuation` primary signal, simulate the triple
  barrier (upper = `compute_target_plan`, lower = `compute_stop_plan` cost-floored, vertical =
  `max_hold_bars`) via `barriers_from_plans` + `label_triple_barrier`, producing the LOCKED
  **net-of-fee** label: `y=1` iff `net_r > 0` after the 12 bps round trip, else `0`.
- **AC2 (row shape):** Each emitted row = entry-time **features** (serve snapshot) + `y` +
  `t0_ms`/`t1_ms` + metadata (`symbol`, `side`, `setup_id`, `regime`, `gross_r`, `net_r`,
  `cost_r`, `exit_reason`, `bars_held`, `complete`, `entry_px`, `stop_px`, `target_px`, `variant`).
- **AC3 (S0 dedup):** Source is `ArchiveDataSource` wrapped in `CleanCandleSource` (collapses
  the WS in-progress candle flood last-wins).
- **AC4 (censoring):** `complete=False` (data ran out before any barrier) rows are **dropped**
  by the writer; only complete rows are persisted.
- **AC5 (artifact):** Output JSONL under `data/research/`, tagged `variant=bt_trackA` (a `bt_*`
  variant). Canonical `data/hl_trading.db` untouched.
- **AC6 (throughput):** Confirm the archive × `hl_trend_continuation` yields ≥3k entries; if
  short (incl. no local archive), **report the shortfall** with the exact VPS run command.
- **AC7 (isolation, HARD §9):** `src/research/` imports no `contracts`; no live module/`scripts/`
  imports `research`; no `requirements.txt` (live) edit. Enforced by `test_hl_research_isolation`.

## Verification checklist (for human + /review)
- [ ] AC1 → `test_hl_research_label_generator::test_hl_label_is_net_of_fee` (net_r = gross_r − cost_r; y flips on cost)
- [ ] AC1/AC2 → `…::test_hl_uptrend_emits_labeled_rows` (trend source fires → rows with full shape)
- [ ] AC3 → `…::test_hl_generate_via_clean_candle_source`
- [ ] AC4 → `test_hl_research_label_writer::test_hl_writer_drops_censored`
- [ ] AC4 → `test_hl_research_label_generator::test_hl_end_of_data_entry_is_censored`
- [ ] AC2/determinism → `…::test_hl_generate_is_deterministic`; no-signal → `…::test_hl_flat_source_emits_no_rows`
- [ ] `max_hold_bars` derivation → `…::test_hl_max_hold_bars_from_time_stop`
- [ ] AC5 → writer creates `data/research/` parent, lines parse as JSON, carry `variant`
- [ ] AC7 → existing `test_hl_research_isolation` passes with the new modules
- [ ] Track boundary: harness library imports no pandas, no `contracts`; CLI not in `scripts/`

## Files to create
- `src/research/null_redis_ops.py` — minimal no-op RedisOperations stub for `OnlineFeatureEngine`
  (`string_set` / `sorted_set_add` / `sorted_set_remove_range_by_score` / `sorted_set_trim`).
- `src/research/label_row.py` — `LabeledRow` frozen dataclass + `to_dict()`.
- `src/research/label_generator.py` — `LabelGenerator` (per-symbol two-phase scan→label) +
  `max_hold_bars_from_plan(...)` pure helper.
- `src/research/label_writer.py` — `write_jsonl(rows, path, *, drop_censored=True) -> int`.
- `src/research/generate_labels.py` — CLI (`main(argv)`; argparse mirrors `run_backtest.py`):
  `ArchiveDataSource` → `CleanCandleSource` → `LabelGenerator` → `write_jsonl`; prints summary +
  `≥3000?` check.
- `tests/unit/test_hl_research_label_generator.py`
- `tests/unit/test_hl_research_label_writer.py`

## Files to modify
- (finish only) `memory/interfaces.md` — new research interfaces.
- (finish only) `Docs/DOC-000-PRD-Index.md` — Research Specs linkage (spec §12 note).

## Files to delete
- None.

## New interfaces
- `research.label_row.LabeledRow(features, y, t0_ms, t1_ms, symbol, side, setup_id, regime,
  entry_px, stop_px, target_px, gross_r, net_r, cost_r, exit_reason, bars_held, complete, variant)`
  · `.to_dict() -> dict`
- `research.label_generator.LabelGenerator(*, strategy_id, config, round_trip_bps=12.0,
  default_max_hold_bars=60)` · `.generate(source) -> list[LabeledRow]`
- `research.label_generator.max_hold_bars_from_plan(target_plan, bar_seconds, default) -> int`
- `research.label_writer.write_jsonl(rows, path, *, drop_censored=True) -> int`
- `research.generate_labels.main(argv=None) -> int`

## Test plan
- TDD: write `test_hl_research_label_generator.py` + `test_hl_research_label_writer.py` first.
- Synthetic in-memory source: a sustained uptrend (ramp closes) with each candle preceded by a
  bid-heavy `L2Book` + an `OI` (mirrors `_InterleavedSource` in the archive test) so the Track-A
  preset gates have real input and `hl_trend_continuation` fires (adx>25, ema9_5m>ema21_5m,
  l2_imbalance confirms; vol-lockout neutralised via the test cfg).
- tmp-archive integration: write `candle`/`l2book`/`oi` gz under the real dir names (reuse the
  archive-test `_write_gz` pattern), drive via `ArchiveDataSource` + `CleanCandleSource`.
- Assertions: rows emitted; `y∈{0,1}`; `net_r==gross_r−cost_r` & `cost_r>0`; `t1>t0`; censored
  detection; writer drop + JSON round-trip + parent-dir creation; determinism; no-signal → none.

## Do not touch
- `src/agents/`, `src/executor/`, `scripts/run_hl.py`, any live path. `requirements.txt`.
- `data/hl_trading.db`. `src/research/labeling.py` / `feature_builder.py` / `clean_candle_source.py`
  (consume only). `src/backtest/*` (import-only).

## Pre-conditions / notes
- Worktree needs `.venv` symlink (done) for `make test-hl`.
- New test FILE must be `test_hl_*.py` AND functions `test_hl_*` (the `-k "test_hl"` gate;
  `make test-hl -k` skips non-`test_hl_*`).
- Research → backtest/exits/strategy/features/domain imports are allowed (§9 one-way). The
  ONLY forbidden import in research is `contracts`.
