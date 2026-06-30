You are executing the /ship workflow for PolyScalper AI.

## What this does

Chains the full plan→implement→finish pipeline in a single session with automatic
quality gates between steps, including **Gate 2.5: `/review`** (structured AC + findings
verdict per `.claude/commands/review.md`) after the full test suite and before doc finish.
Otherwise same as running `/plan-feature`, `/implement`, `/review`, and `/finish` separately,
but with enforced gates and no manual handoff.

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

**Gate 2.5:** If `/review` verdict is **NEEDS WORK**, STOP before Phase 3 (same as any other gate).

---

## Session record vs full brief (read this)

**Problem:** If `.claude/briefs/current.md` is only a one-line pointer after `/ship`, it is impossible to tell that gates ran or what changed.

**Contract:**

1. **Canonical spec for the feature** lives in `.claude/briefs/<slug>.md` (full brief: AC, files, test plan). That file is the source of truth for `/implement` and `/review`.

2. **`.claude/briefs/current.md` must be a session ledger for the whole run**, not a stub. While `/ship` is in progress it MUST duplicate the slug brief (same sections). After Phase 3, replace the body with a **Ship session record** (see §3.7) so the *last completed* ship leaves an audit trail: gates, commands, pass counts, archived brief path.

3. Prefer a rich `current.md` over a single “see archive” line. Optional duplicate: `.claude/briefs/last-ship-session.md` only if you split concerns.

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

If a **previous feature brief** still exists at `.claude/briefs/<old-slug>.md` and is done, move it to the appropriate archive (same rules as §3.6). If `current.md` is only a **Ship session record** from the last run, you may overwrite it without archiving, or copy it to `.../Archive/YYYY-MM-DD-session-record-prior.md` for history.

Write the brief to BOTH:
1. `.claude/briefs/<slug>.md` — permanent (keep for the whole session; archived in Phase 3)
2. `.claude/briefs/current.md` — **same content as (1)** until Phase 3 (not a summary — full brief so any tool that only opens `current.md` sees the whole plan)

Use the standard brief format (both files identical at end of Phase 1):
```
# Brief: [Feature name]
**Spec:** [SPEC-XXX or "N/A"]  **Date:** [today's date]
**Track:** [HL | Polymarket | Unified — drives make test-hl vs make test during Phase 2]
**Slug:** <slug> (filename without .md)

## Goal (1–3 sentences)
[What shipped and what is explicitly out of scope]

## Acceptance criteria
[Copy-paste verbatim from spec — do not summarise]

## Verification checklist (for human + /review)
- [ ] Each AC mappable to a test or manual step (list test module::name or “manual: …”)
- [ ] Track boundaries (no contracts in HL files, etc.) called out if risky

## Files to modify
## Files to create
## Files to delete (if any)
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

Also append to `.claude/briefs/current.md` (after the brief body) a **running** section you update through the session:

```
---

## /ship session progress (ephemeral — replaced by session record at end)

| Step | Status | Evidence |
|------|--------|----------|
| Phase 1 plan | done | slug brief path |
| Gate 1 lint | pending | (paste `make lint` result line) |
| Phase 2 implement | pending | |
| Gate 2 tests | pending | (paste pass/skip counts) |
| Gate 2.5 /review | pending | verdict PASS / PASS WITH WARNINGS / NEEDS WORK |
| Phase 3 finish | pending | |
| Gate 3 lint | pending | |
```

Update this table after each gate/phase so `current.md` always proves where the pipeline is.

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

### 2.0 Branch setup (isolation tier)

Before writing code, put the session on the right branch using the shared, agent-neutral
mechanics (`Docs/DOC-011-Branch-PR-Worktree-Workflow.md`). Read the brief's
`**Isolation:**` field (default `branch`):

```bash
scripts/start_brief.sh <slug>            # branch tier (default): feature branch in main tree
# scripts/new_worktree.sh <slug>         # worktree tier: isolate in .worktrees/<slug>, cd there
# scripts/start_brief.sh <slug> --inline # inline tier: stay on master (quick fix)
```

If `start_brief.sh` exits non-zero (dirty tracked tree / unrelated branch / collision),
**STOP** and surface it — do not force past it. All Phase 2 edits land on this branch; the
PR is opened in Phase 3 (`/finish`).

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

## GATE 2.5: /review (extra validation)

After Gate 2 passes, **before Phase 3**, run the full **`/review` workflow** from
`.claude/commands/review.md` (same steps and verdict format as a standalone `/review`).

### 2.5.1 Brief path

Use the **canonical slug brief**: `.claude/briefs/<slug>.md` (must still exist — not yet archived).
If that file is missing, fall back to `.claude/briefs/current.md` only if it still contains the full brief body (not only a session record).

### 2.5.2 Steps (mirror `review.md`)

1. Read that brief in full.
2. Read **all** files listed under "Files to modify" and "Files to create"; read `tests/conftest.py`.
3. **Tests:** Run the track command from the brief (`make test-hl` and then `make test` if HL track, else `make test`). **Carry-forward:** if the **identical** command(s) already succeeded in Gate 2 and **no source/test files changed** after Gate 2, you may skip re-run and state in the review: `Tests: carried forward from Gate 2 — [N] passed, [M] failed/skipped`.
4. **Lint:** `make lint`. **Carry-forward:** if Gate 1/3 lint already ran with no edits since, you may skip and state `Lint: carried forward — clean`.
5. Map **every** acceptance criterion to PASS / PARTIAL / FAIL / SKIP / DEFERRED → /finish per `review.md` §5.
6. Apply **Findings** (blockers, warnings, notes) and **Verdict** per `review.md` §6–§7. Print the **exact** `/review verdict — …` block format from `review.md` §7 in the assistant response.

### 2.5.3 Abort rules

- Verdict **NEEDS WORK** → **STOP.** Do not start Phase 3.

```
/ship STOPPED at Gate 2.5 — /review NEEDS WORK

Blockers:
  [paste from review Findings]

Fix the blockers, then resume from Phase 2 (or Gate 2) as appropriate. You may run
`/review` alone before re-invoking /ship Phase 3+finish.
```

- Verdict **PASS WITH WARNINGS** → continue to Phase 3. Copy warnings into the §3.7 session record under **Review warnings**.
- Verdict **PASS** → continue to Phase 3.

Update the **/ship session progress** table in `current.md`: set Gate 2.5 row to `done` and paste the single-line verdict.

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

Move **`.claude/briefs/<slug>.md`** to the appropriate archive directory (the slug file — not only a mental archive):
- HL: `.claude/briefs/Hyperliquid/briefs/Archive/YYYY-MM-DD-<slug>.md`
- Poly: `.claude/briefs/Polymarket/archive/YYYY-MM-DD-<slug>.md`
- **Unified / cross-track:** use the archive that matches the primary code touched (HL-heavy → Hyperliquid archive), and say so in the session record.

If the slug file was already archived in a prior step, do not duplicate; ensure exactly one archived copy exists.

### 3.7 Replace `current.md` with a Ship session record (mandatory)

After archiving, **overwrite** `.claude/briefs/current.md` with a short but complete audit (not a single “see archive” line). Use this template:

```
# Last /ship session

**Feature:** [name]
**Date:** YYYY-MM-DD
**Argument:** [user’s /ship args]
**Brief (archived):** `.claude/briefs/.../Archive/YYYY-MM-DD-<slug>.md`

## Gates
- Gate 1 lint: PASS/FAIL — command: `make lint`
- Gate 2 tests: PASS/FAIL — command: `make test` or `make test-hl` + `make test` if HL
  - Result line: e.g. `1333 passed, 1 skipped`
- Gate 2.5 /review: PASS / PASS WITH WARNINGS / NEEDS WORK (see `.claude/commands/review.md`)
- Gate 3 lint: PASS/FAIL

## Review warnings (only if verdict was PASS WITH WARNINGS)
- [paste numbered warnings from /review]

## Deliverables
- Files modified: [bullets or count + list]
- Files created: [list]
- Files deleted: [list]
- Tests added: [list]

## Docs
- DOC-004: appended ✓ / skipped (why)
- DOC-009: appended ✓
- memory/interfaces.md: updated ✓ / skipped
```

This file is what humans open to trust that the full flow ran.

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

Gate 2.5 (/review):
  ✓ /review workflow completed — verdict: [PASS | PASS WITH WARNINGS]
  (If NEEDS WORK, /ship would have stopped — do not print complete)

Phase 3 (Finish):
  ✓ memory/interfaces.md updated (or skipped)
  ✓ DOC-004 updated
  ✓ DOC-009 updated
  ✓ DOC-010 checked (or skipped)
  ✓ Brief archived
  ✓ `.claude/briefs/current.md` rewritten as **Ship session record** (§3.7)
  ✓ Gate 3: lint clean

Files changed: [total count]
  Modified: [list]
  Created: [list]

Ready for review. To commit: review changes, then ask me to commit.
```

Note: /ship does NOT auto-commit. The work sits on the feature branch from Phase 2.0
(`<slug>`, or `.worktrees/<slug>` for the worktree tier). The user should review all
changes first, then commit and run `/finish` — which pushes the branch and opens the PR.
Deploy is post-merge via `/deploy`, never from /ship. This is a safety measure — the
pipeline may have made many changes across many files, and live trading code never ships
straight from a branch.

---

## Phase 4: Handoff (non-blocking)

After the ship report (and regardless of whether the user has committed yet), invoke the
**`pm-handoff` skill** (`.claude/skills/pm-handoff/SKILL.md`). It records what just shipped to
`.claude/state/roadmap.md`, re-ranks the remaining work (build-logic → keystone → Notion priority),
and prints a paste-ready baton for the next piece.

This step is **non-blocking and advisory**: it never gates the ship and it **never starts the next
build** — it stops at a recommendation you choose to pick up (usually in a fresh session). If the skill
errors or Notion is offline, note it and finish anyway; the ship is already complete.
