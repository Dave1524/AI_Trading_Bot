# Brief (STUB): RESEARCH-001 — Combinatorial Purged CV splitter (S2→S3 validation infra)

**Spec:** RESEARCH-001 §6 (Validation protocol), §10 (Spike) · **Track:** HL (research-only, `src/research/`)
**Source:** [Spike: meta-labeler training harness](https://app.notion.com/p/38a8d7681ede81b384f0f9c6ba521107) · `Docs/Research_Specs/RESEARCH-001-meta-labeling-research-factory.md` §6
**depends-on:** the Track-A label rows (they carry `t0_ms`/`t1_ms`) — but **unit-testable on synthetic windows now**, so this can land BEFORE / in parallel with the VPS dataset run.
**edge-gate status:** needs-CPCV — this IS the H2-test validation infra (no strategy promoted by it).

## Goal (one paragraph)
Ship the pure **Combinatorial Purged Cross-Validation** splitter the meta-labeler trains/validates under
(RESEARCH-001 §6): split the labeled sample into **S=16** groups, test on every **k=8**-group combination
(C(16,8)=12,870 paths), **purge** any training sample whose label window `[t0_ms, t1_ms]` overlaps a test
window, and **embargo** an additional `1.1×` the vertical-barrier span after each test block. Input is the
`[t0_ms, t1_ms]` windows the label generator already emits per row; output is the train/test index folds.
Pure + dependency-free (no `scikit-learn`, no dataset needed to unit-test — synthetic overlapping windows
prove purge/embargo correctness). This is the leakage guard that stops the meta-labeler from training on
samples whose outcomes overlap the test set — "a primary reason ML funds fail" (§6).

## Why this next (one line)
Build-logic-first + dependency-free + keystone-aligned: the meta-labeler (#2) cannot be honestly validated
without it, and it can be built/tested now while the ≥3k dataset is generated on the VPS in parallel.

## Scope hints (for /plan-feature to expand — NOT a full brief)
- Lives in `src/research/` (isolation test covers it; no `contracts`, not importable by live).
- Pure functions over `[t0,t1]` windows; named `test_hl_*` tests (purge removes overlaps, embargo extends,
  path count = C(16,8), no train/test index leakage, boundary cases).
- Out of scope: the model itself, sizing, the H2 verdict (slice #2); no ML deps installed here.

## Pre-conditions
- Worktree needs a `.venv` symlink (`ln -sfn /Users/davehamelink/dev/AI_Trading_Bot/.venv .venv`).
- Verify against the LOCKED params in §6 / the Notion spike page (S=16, k=8, embargo 1.1×) before coding.
