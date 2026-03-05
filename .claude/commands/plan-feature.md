You are executing the /plan-feature workflow for PolyScalper AI.

## Your job

Produce `.claude/briefs/current.md` — a dense, implementation-ready brief that the
/implement command will use. The brief must contain everything needed to implement
the feature without reading additional files.

## Arguments

The user invoked this as: /plan-feature $ARGUMENTS

## Steps

### 1. Read the interface registry

Read `memory/interfaces.md` from the auto-memory directory:
`/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`

If that file does not exist, read the in-repo copy at `memory/interfaces.md` (workspace root).

This gives you current public interfaces without opening source files.

### 2. Read the spec (if a spec ID was given)

If $ARGUMENTS contains a spec ID (SPEC-000 through SPEC-008 or STRAT-001 through STRAT-005),
read the corresponding file:
- Architecture specs: `Docs/Architecture_Specs/`
- Strategy specs: `Docs/Strategy_Specs/`

If $ARGUMENTS is a description (not a spec ID), use it as the feature goal and skip this step.

### 3. Read relevant source files

Read ONLY the source files you will need to modify or understand for this feature — guided
by interfaces.md. Do not browse the full codebase. If you are unsure which files are relevant,
read interfaces.md again before opening source files.

### 4. Ask clarifying questions if needed

If acceptance criteria are ambiguous or you must choose between approaches, ask ONE targeted
question. Otherwise skip this step.

### 5. Write the brief to a unique named file AND current.md

**Derive a filename slug** from $ARGUMENTS:
- If $ARGUMENTS contains a PR label like "PR K" or "pr-k", use it: `pr-k-agent-observability.md`
- If $ARGUMENTS contains a SPEC ID like "SPEC-004", use it: `spec-004-executor.md`
- Otherwise, kebab-case the first 5 words of the description: `add-latency-tracking.md`

**Before writing, archive the existing brief** (if any):
- If `.claude/briefs/current.md` exists AND its slug does not match the new brief's slug,
  MOVE it (do not copy) to the correct archive directory using the Bash `mv` command.
- Use the first line of the existing file (the `# Brief: ...` heading) to derive the archive name.
- **Parallel-agent safety**: if `.claude/briefs/<slug>.md` already exists as a named file,
  the prior brief is safe — skip the archive step to avoid clobbering another agent's work.

**Archive directory by track** — detect from the brief slug or heading:
- HL brief (slug starts with `hl-`): `mv <brief> .claude/briefs/Hyperliquid/briefs/Archive/<date>-<slug>.md`
- Polymarket brief (all others): `mv <brief> .claude/briefs/Polymarket/archive/<date>-<slug>.md`

Always use `mv`, never Read+Write. The source file must not remain after archiving.

**Then write the brief to TWO locations:**
1. `.claude/briefs/<slug>.md` — permanent named copy (the canonical source of truth)
2. `.claude/briefs/current.md` — also overwrite for single-agent `/implement` convenience

**Parallel workflow**: When multiple Claude instances work simultaneously, each uses its
own named brief file. Tell `/implement` and `/finish` which brief to use:
```
/implement .claude/briefs/<slug>.md
/finish .claude/briefs/<slug>.md
```
This keeps each instance independent of `current.md`.

Write the brief using this exact format:

```
# Brief: [Feature name]
**Spec:** [SPEC-XXX or "N/A"]  **Date:** [today's date]

## Acceptance criteria
[Copy-paste verbatim from spec — do not summarise or paraphrase]

## Files to modify
- src/path/to/file.py — what changes (be specific: add function X, extend class Y)

## Files to create
- src/path/to/new_file.py — what it contains
- tests/unit/test_xxx.py — what it tests

## New interfaces
FunctionName(arg: Type, arg2: Type) → ReturnType
GET /api/endpoint → ResponseType

## Test plan
- unit: tests/unit/test_xxx.py — mock redis, assert fields populated
- integration: tests/integration/test_yyy.py — verify end-to-end flow

## Do not touch
- [list modules out of scope — be explicit]

## Pre-conditions / notes
[Confirmed assumptions about existing state, e.g. "trade:log:* has setup_id field since PR I"]
```

### 6. Print summary

After writing the brief, print:
```
Brief written to:
  .claude/briefs/<slug>.md  (permanent)
  .claude/briefs/current.md (for /implement)

Files to touch: [count]
  Modify: [list]
  Create: [list]

New interfaces:
  [list]

Test files:
  [list]

→ Run /clear then /implement
```
