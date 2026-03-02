# Design: Claude Code Workflow Commands

**Date:** 2026-03-01
**Status:** Approved
**Problem:** Each implementation session re-reads 5+ project docs and multiple source files before writing a single line of code. Planning and implementation are mixed in the same context window, causing context exhaustion and repeated codebase rediscovery.

---

## Solution

Three slash commands that enforce a clean separation between planning and implementation sessions, plus a compact interface registry that replaces most per-session source reading.

---

## File Locations

```
.claude/commands/plan-feature.md     ← invoked as /plan-feature
.claude/commands/implement.md        ← invoked as /implement
.claude/commands/finish.md           ← invoked as /finish
.claude/briefs/current.md            ← written by /plan-feature, read by /implement
.claude/briefs/archive/              ← /finish moves completed briefs here
memory/interfaces.md                 ← compact interface registry, updated by /finish
```

---

## Brief Format

Produced by `/plan-feature`, consumed by `/implement`. Lives at `.claude/briefs/current.md`.

```markdown
# Brief: [Feature name]
**Spec:** SPEC-XXX  **Date:** YYYY-MM-DD

## Acceptance criteria
(verbatim from spec — no summarising)

## Files to modify
- src/path/to/file.py — what changes

## Files to create
- tests/unit/test_xxx.py

## New interfaces
FunctionName(arg: Type) → ReturnType
GET /api/endpoint → ResponseSchema

## Test plan
- unit: what to mock, what to assert
- integration: what flow to verify

## Do not touch
- src/agents/, src/risk/  (or whichever are out of scope)

## Pre-conditions / notes
Any confirmed assumptions about existing state
```

---

## Command Designs

### `/plan-feature [spec-id or description]`

**Purpose:** Understand what to build, explore only relevant codebase parts, produce the brief.

**Execution steps:**
1. Read `memory/interfaces.md` — understand current interfaces without opening source files
2. If a spec ID is given, read that spec from `Docs/Architecture_Specs/` or `Docs/Strategy_Specs/`
3. Read only source files directly relevant to the feature (guided by interfaces.md)
4. Ask 1-2 clarifying questions if acceptance criteria are ambiguous
5. Write `.claude/briefs/current.md` in the standard format above
6. Print summary: files to touch, new interfaces, estimated scope

**Does NOT:** Read DOC-004, DOC-009, DOC-010, or any file not relevant to this feature.

---

### `/implement`

**Purpose:** Implement the feature in the brief. No planning, no spec reading.

**Execution steps:**
1. Read `.claude/briefs/current.md` — if missing, stop and say "no brief found, run /plan-feature first"
2. Read only the files listed under "Files to modify/create"
3. Read `tests/conftest.py` for shared fixtures
4. Implement code + tests together per the brief
5. Run `make test` before declaring done
6. Do not update any project docs

**Does NOT:** Read specs, browse the codebase, update DOC-004/009/010.

---

### `/finish`

**Purpose:** Wrap up after tests pass — update all project docs, refresh interface registry, archive brief.

**Execution steps:**
1. Confirm `make test` passes (run it if not already done)
2. Update `memory/interfaces.md` with any new/changed interfaces from the brief
3. Append session entry to `Docs/DOC-004-Development_Plan.md`
4. Append new learnings to `Docs/DOC-009-Lessons_Learned.md`
5. Add any discovered issues to `Docs/DOC-010-Snag_List.md`
6. Move `.claude/briefs/current.md` → `.claude/briefs/archive/YYYY-MM-DD-[feature].md`
7. Print checklist of what was updated

---

## Interface Registry (`memory/interfaces.md`)

Compact, grouped by module. Updated incrementally by `/finish`.

```markdown
## agents/executor_agent.py
ExecutorAgent(name, config: GlobalConfig, redis_client: RedisClient)
  .run_cycle() → None

## dashboard_api/routes/trade_log.py
GET /api/trade-log                  → list[TradeLogEntry]
GET /api/trade-log/{id}/context     → TradeContext          [PR J, 2026-03-01]

## executor/fusion.py
fuse_signals(ta, narrative, weights, config) → FusionResult
```

---

## CLAUDE.md Change

Replace the `## Session Workflow` section (currently steps 1-5) with:

```markdown
## Session Workflow
Use the three slash commands — each maps to a separate session:
- `/plan-feature <spec-id>` — explore codebase + produce brief (planning session)
- `/implement` — build from brief only (implementation session; start with /clear)
- `/finish` — update docs, interface registry, archive brief (after tests pass)
```

---

## Workflow Diagram

```
/plan-feature SPEC-008
  → reads: interfaces.md + spec + relevant source
  → writes: .claude/briefs/current.md
  → /clear

/implement
  → reads: briefs/current.md + listed source files + conftest
  → writes: code + tests
  → runs: make test

/finish
  → runs: make test (confirm)
  → updates: interfaces.md, DOC-004, DOC-009, DOC-010
  → archives: briefs/current.md → briefs/archive/
```

---

## Permissions (Cursor `.cursor/cli.json`)

Required permissions for the workflow commands are defined in `.cursor/cli.json` (project-specific). Cursor uses these to avoid prompting for every read/write/shell during plan/implement/finish.

### Mapping: command → permission

| Command        | Read | Write | Shell |
|----------------|------|-------|-------|
| `/plan-feature` | `memory/interfaces.md` (or auto-memory path), `Docs/**`, `src/**`, `.claude/briefs/current.md` | `.claude/briefs/current.md` | (verification only: `ls`, `grep`, etc.) |
| `/implement`   | `.claude/briefs/current.md`, files listed in brief, `tests/conftest.py`, `src/**`, `tests/**` | `src/**`, `tests/**` | `make` (for `make test`) |
| `/finish`      | `.claude/briefs/current.md`, `Docs/DOC-004*`, `DOC-009*`, `DOC-010*`, `memory/**` | `memory/interfaces.md`, both in-repo and auto-memory path, `Docs/DOC-004*`, `DOC-009*`, `DOC-010*`, `.claude/briefs/archive/*.md` | `make`, `mv`, `git` (for commits) |

### Allow list in `cli.json`

- **Shell:** `make`, `mv`, `git`, `ls`, `grep`, `head`, `cat`, `wc` (run tests, archive brief, commit, verify).
- **Read:** `memory/**`, `.claude/**`, `Docs/**`, `src/**`, `tests/**`, `CLAUDE.md`, `config/**`, `pyproject.toml`, `Makefile`, and the auto-memory path for `interfaces.md` (so `/plan-feature` and `/finish` can read it without prompts).
- **Write:** `memory/interfaces.md`, `.claude/briefs/current.md`, `.claude/briefs/archive/**`, `Docs/DOC-004-Development_Plan.md`, `Docs/DOC-009-Lessons_Learned.md`, `Docs/DOC-010-Snag_List.md`, `src/**`, `tests/**`, `CLAUDE.md`, and the auto-memory path for `interfaces.md` (so `/finish` can update both copies).

### Gaps and notes

- **Auto-memory path:** The path `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md` is machine-specific. If the project is used on another machine, either create the same path there or rely on the in-repo `memory/interfaces.md` only (and remove the absolute-path Read/Write entries from `cli.json`).
- **Git:** `Shell(git)` allows all git subcommands. To restrict further, use e.g. `Shell(git:add)`, `Shell(git:commit)`, `Shell(git:status)` if supported.
- **Other shells:** Commands like `pytest` or `python` are only run via `make test`; no separate `Shell(pytest)` is required.
- **.gitignore:** `.cursor/` is ignored; `!.cursor/cli.json` is used so the permissions file can be committed.
