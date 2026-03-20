You are executing the /ship workflow for PolyScalper AI.

## What this does

Chains the full plan→implement→finish pipeline in a single session with automatic
quality gates between steps. This is the same as running `/plan-feature`, `/implement`,
and `/finish` separately, but with enforced test gates and no manual handoff.

The individual commands still exist and work independently. Use `/ship` when you want
the full pipeline with guardrails. Use the individual commands when you only need one step.

## Arguments

The user invoked this as: /ship $ARGUMENTS

$ARGUMENTS is passed directly to the planning phase (same args as /plan-feature):
- A spec ID: "SPEC-004", "STRAT-003"
- A description: "add WebSocket reconnect metrics"
- A PR label: "PR K agent observability"

## Abort rules

At any gate, if checks fail, STOP and report exactly where the pipeline stopped.
Do NOT skip gates. Do NOT continue past a failure. The user can fix the issue and
resume with the individual command for the failed step.

---

## Phase 1: Plan

### 1.1 Read the interface registry

Read `memory/interfaces.md` from the auto-memory directory:
`/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`

If that file does not exist, read the in-repo copy at `memory/interfaces.md` (workspace root).

### 1.2 Read the spec (if a spec ID was given)

If $ARGUMENTS contains a spec ID (SPEC-000 through SPEC-008 or STRAT-001 through STRAT-005),
read the corresponding file:
- Architecture specs: `Docs/Architecture_Specs/`
- Strategy specs: `Docs/Strategy_Specs/`

If $ARGUMENTS is a description (not a spec ID), use it as the feature goal and skip this step.

### 1.3 Read relevant source files

Read ONLY the source files you will need to modify or understand for this feature — guided
by interfaces.md. Do not browse the full codebase.

### 1.4 Ask clarifying questions if needed

If acceptance criteria are ambiguous or you must choose between approaches, ask ONE targeted
question and wait for the answer. Otherwise skip this step.

### 1.5 Write the brief

Derive a filename slug from $ARGUMENTS (same rules as /plan-feature):
- PR label → `pr-k-agent-observability.md`
- SPEC ID → `spec-004-executor.md`
- Description → kebab-case first 5 words: `add-websocket-reconnect-metrics.md`

Archive any existing `.claude/briefs/current.md` to the appropriate archive directory
(HL → `.claude/briefs/Hyperliquid/briefs/Archive/`, Poly → `.claude/briefs/Polymarket/archive/`).

Write the brief to BOTH:
1. `.claude/briefs/<slug>.md` — permanent
2. `.claude/briefs/current.md` — convenience

Use the standard brief format:
```
# Brief: [Feature name]
**Spec:** [SPEC-XXX or "N/A"]  **Date:** [today's date]

## Acceptance criteria
[Copy-paste verbatim from spec — do not summarise]

## Files to modify
## Files to create
## New interfaces
## Test plan
## Do not touch
## Pre-conditions / notes
```

### 1.6 Print plan summary

```
/ship Phase 1 complete — Brief written

Brief: .claude/briefs/<slug>.md
Files to touch: [count]
  Modify: [list]
  Create: [list]

Proceeding to Phase 2: Implement...
```

---

## GATE 1: Lint check

Run:
```bash
make lint
```

If lint fails on files listed in the brief (not pre-existing issues), fix them before proceeding.
Pre-existing lint issues in files NOT touched by this feature are acceptable — do not fix them.

---

## Phase 2: Implement

### 2.1 Read the brief and listed source files

Read `.claude/briefs/current.md` and ALL files listed under "Files to modify" and "Files to create".
Also read `tests/conftest.py` for shared fixtures.

Do NOT read spec files, DOC-004, DOC-009, or DOC-010.

### 2.2 Implement

Follow the brief exactly. Work in this order:

1. Write tests first (TDD) — they should fail before implementation
2. Write the implementation to make tests pass
3. Never bypass risk management checks or circuit breakers
4. All new agents must publish heartbeats via BaseAgent
5. Use absolute imports: `from contracts import ...`, `from domain import ...`

### 2.3 Run track-appropriate tests

**Choose based on the brief's track:**

- **HL brief** (slug starts with `hl-` or brief declares track: HL):
  ```bash
  make test-hl
  ```

- **Polymarket brief** (all others):
  ```bash
  make test
  ```

All tests must pass before proceeding.

### 2.4 Print implementation summary

```
/ship Phase 2 complete — Implementation done

Tests: [N] passed, [M] failed
Files modified: [list]
Files created: [list]

Proceeding to Gate 2...
```

---

## GATE 2: Full test suite

This is the critical gate — run the FULL relevant test suite even if you ran a subset during
implementation:

- **HL track:**
  ```bash
  make test-hl
  ```
  If HL tests pass, ALSO run `make test` to catch cross-track regressions.

- **Polymarket track:**
  ```bash
  make test
  ```

**If any test fails: STOP.** Report which tests failed and say:
```
/ship STOPPED at Gate 2 — test failures

Failed tests:
  [list of failures with file:test_name]

Fix these, then resume with:
  /finish
```

Do NOT proceed to Phase 3 with failing tests.

---

## Phase 3: Finish

### 3.1 Read doc tails

In a single parallel batch, read:
- The brief (full)
- Last 40 lines of `memory/interfaces.md`
- Last 30 lines of `Docs/DOC-004-Development_Plan.md`
- Last 30 lines of `Docs/DOC-009-Lessons_Learned.md`

Only read `Docs/DOC-010-Snag_List.md` if the brief has a `## Snags` or `## Tech Debt` section.

### 3.2 Update memory/interfaces.md

Extract new and changed interfaces from the brief. Append to `memory/interfaces.md`.
Skip if no new interfaces.

Sync to auto-memory:
```bash
cp memory/interfaces.md /Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md
```

### 3.3 Update DOC-004

Append a session entry to `Docs/DOC-004-Development_Plan.md`:
```
### [YYYY-MM-DD] — [Feature name]
- Spec: [SPEC-XXX or N/A]
- Files modified: [list]
- Files created: [list]
- New interfaces: [list]
- Tests added: [list]
```

### 3.4 Update DOC-009

Append to `Docs/DOC-009-Lessons_Learned.md`. If nothing new was learned:
```
### [YYYY-MM-DD] — [Feature name]
No new lessons — implementation matched brief.
```

### 3.5 Update DOC-010 (conditional)

Only if the brief had a Snags/Tech Debt section.

### 3.6 Archive the brief

Move the brief to the appropriate archive directory:
- HL: `.claude/briefs/Hyperliquid/briefs/Archive/YYYY-MM-DD-<slug>.md`
- Poly: `.claude/briefs/Polymarket/archive/YYYY-MM-DD-<slug>.md`

---

## GATE 3: Final lint

```bash
make lint
```

If lint fails on files touched in this session, fix before completing.

---

## Completion

Print the full ship report:

```
/ship complete — [Feature name]

Phase 1 (Plan):
  ✓ Brief written → .claude/briefs/<slug>.md
  ✓ Gate 1: lint clean

Phase 2 (Implement):
  ✓ Tests first, then implementation
  ✓ [N] tests passing ([make test | make test-hl])
  ✓ Gate 2: full suite green

Phase 3 (Finish):
  ✓ memory/interfaces.md updated (or skipped)
  ✓ DOC-004 updated
  ✓ DOC-009 updated
  ✓ DOC-010 checked (or skipped)
  ✓ Brief archived
  ✓ Gate 3: lint clean

Files changed: [total count]
  Modified: [list]
  Created: [list]

Ready for review. To commit: review changes, then ask me to commit.
```

Note: /ship does NOT auto-commit. The user should review all changes first and
explicitly request a commit. This is a safety measure — the pipeline may have made
many changes across many files.
