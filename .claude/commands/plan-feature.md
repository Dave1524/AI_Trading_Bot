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

### 5. Write `.claude/briefs/current.md`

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
Brief written to .claude/briefs/current.md

Files to touch: [count]
  Modify: [list]
  Create: [list]

New interfaces:
  [list]

Test files:
  [list]

→ Run /clear then /implement
```
