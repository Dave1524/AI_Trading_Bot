# Last /ship session

**Feature:** RESEARCH-001 Spike, slice 2 — Track-A net-of-fee label generation (S2 harness)
**Date:** 2026-06-27
**Argument:** `/ship Track-A label generation — generate the meta-labeler training set (RESEARCH-001 DEV-B)`
**Brief (archived):** `.claude/briefs/Hyperliquid/briefs/Archive/2026-06-27-hl-track-a-label-generation.md`

## Gates
- Gate 1 lint: PASS — `make lint` (ruff) clean
- Gate 2 tests: PASS — `make test-hl` **2170 passed**; `make test` **3632 passed, 1 skipped**
  - New: 19 research label tests; full research suite 48 passed (incl. isolation guard)
- Gate 2.5 /review: **PASS WITH WARNINGS** (see `.claude/commands/review.md`) — 6 AC PASS / 1 SKIP (AC6 throughput), 0 blockers
- Gate 3 lint: PASS — `make lint` clean (re-run after doc edits)

## Review warnings (verdict was PASS WITH WARNINGS)
1. **Dataset not produced this session — only the harness.** The LOCKED ≥3–5k labeled set requires the
   Track-A archive, absent locally (`data/raw` missing; only one golden test fixture). The archive is
   VPS-only. Run there to generate + confirm throughput:
   `PYTHONPATH=src python -m research.generate_labels --symbols BTC --start <d0> --end <d1> --data-dir data/raw --out data/research/labels_trackA_hl_trend_continuation.jsonl`
   Expected per spec §11 ("the harness shipped this session ... for volume") / §12 (throughput risk) — not a code defect.

## Key decisions (deviations flagged)
- Entry features = live `OnlineFeatureEngine` snapshot, NOT 1m-only `ResearchFeatureBuilder` (can't supply the
  5m EMAs `hl_trend_continuation` gates direction on; engine snapshot is the serve vector + superset).
- Thin research harness (NOT single-position `PipelineBacktester`) — labels every overlapping entry for CPCV.
- No optional veto gate applied — the meta-labeler IS the future veto; skip only on None stop/target plan.
- `max_hold_bars = target_plan.time_stop_sec / bar_seconds`; JSONL (pandas-free library); CLI in `src/research/`.

## Deliverables
- Files created (src/research/, 5): `label_row.py`, `label_generator.py`, `label_writer.py`,
  `null_redis_ops.py`, `generate_labels.py` (CLI)
- Files created (tests, 2): `tests/unit/test_hl_research_label_generator.py`,
  `tests/unit/test_hl_research_label_writer.py`
- Files modified: none (live code) — docs only
- Files deleted: none
- Tests added: 18 (14 generator/CLI + 4 writer)

## Docs
- DOC-004: appended ✓ (2026-06-27 session entry)
- DOC-009: appended ✓ (6 lessons — builder-vs-engine, label-every-entry, no-pre-veto, structural-stop
  censoring trap, CLI-not-in-scripts, harness-ships-dataset-is-a-VPS-run)
- DOC-010: skipped (brief had no Snags/Tech Debt section)
- memory/interfaces.md: updated ✓ + synced to auto-memory (research/ label-generation section)

## Not done by /ship
- No commit (review changes first, then ask to commit). No VPS deploy (research-only, off the live path).
- The ≥3k production dataset run (VPS archive) — see Review warning #1.
