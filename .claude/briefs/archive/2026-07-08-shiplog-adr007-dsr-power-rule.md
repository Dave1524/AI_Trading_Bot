# Last /ship session

**Feature:** ADR-007 §3 — DSR-power sample-sufficiency rule (replace the LOCKED 3,000-trade floor)
**Date:** 2026-07-03
**Argument:** `research-001-adr007-dsr-power-rule` — implement ADR-007 decision #3: replace `_LOCKED_MIN_TRADES = 3000` in `src/research/generate_labels.py` with a DSR-power sufficiency rule sized to bar cadence (CPCV path count S=16/k=8 + stationary block-bootstrap); amend RESEARCH-001 §8/§12 to cross-reference ADR-007. Out of scope: the Track-A run, DEV-C sizing, DEV-D robustness.
**Brief (archived):** `.claude/briefs/Hyperliquid/briefs/Archive/2026-07-03-research-001-adr007-dsr-power-rule.md`

## Gates
- Gate 1 lint: PASS — command: `make lint`
- Gate 2 tests: PASS — command: `make test-hl` then `make test` (HL track)
  - `make test-hl`: 2445 passed
  - `make test`: 4034 passed, 1 skipped (pre-existing, unrelated)
- Gate 2.5 /review: PASS (0 blockers, 0 warnings, 3 informational notes)
- Gate 3 lint: PASS — command: `make lint`

## Review notes (informational, non-blocking)
1. The floor is sized off the run's realized `mean_bars_held` (the ADR's "well-separated trades"), so it is mildly data-dependent — deliberate and more honest than a magic constant; deterministic given the data (fixed bootstrap seed).
2. `deflated_benchmark` defaults to 0 at the single-config label-gen stage (cross-trial Sharpe variance is unknown here); the CPCV path count is wired as `n_trials` and deflation activates at §5 against the §7 registry — faithful to "§5 promotion bar unchanged".
3. The block-bootstrap moments move the floor only slightly (per-trade SR* is small ⇒ SE factor ≈ 1); it is the ADR-mandated robustness component, and its small magnitude is itself informative, not a defect.

## Deliverables
- Files created (2): `src/research/sample_sufficiency.py`, `tests/unit/test_hl_research_sample_sufficiency.py` (22 tests)
- Files modified (3 code/doc): `src/research/deflated_sharpe.py` (+`min_track_record_length`), `src/research/generate_labels.py` (drop `_LOCKED_MIN_TRADES`; `_summary` reports the floor), `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` (§8/§10/§12 cross-reference ADR-007)
- Also carried in the branch: `.claude/state/roadmap.md` (this task's pm-handoff baton, pre-existing on master)
- Files deleted: none
- Tests added: `test_hl_research_sample_sufficiency.py` (22)

## Docs
- DOC-004: appended ✓
- DOC-009: appended ✓ (3 lessons — gate-the-invariant-not-the-proxy; invert-the-primitive; don't-fabricate-a-deflation-input)
- DOC-010: skipped (no Snags/Tech Debt section in brief)
- memory/interfaces.md: updated ✓ (+ synced to auto-memory)
