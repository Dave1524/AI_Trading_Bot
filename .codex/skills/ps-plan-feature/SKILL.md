---
name: ps-plan-feature
description: PolyScalper workflow (/plan-feature): produce `.claude/briefs/current.md` as a dense, implementation-ready brief. Use only when the user explicitly asks to run the plan-feature workflow for this repo.
metadata:
  short-description: Write an implementation brief
---

# PolyScalper /plan-feature (Codex Skill)

## Goal

Produce `.claude/briefs/current.md` (and a permanent named copy in `.claude/briefs/`) that contains everything needed to implement a feature **without reading additional files** during implementation.

## Inputs

The user provides either:
- A spec ID like `SPEC-004` / `STRAT-003`, or
- A plain-English feature description.

## Workflow

### 1) Read the interface registry first

Read `memory/interfaces.md` from the auto-memory directory if present:

- `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`

If it does not exist or is inaccessible, read the in-repo copy:

- `memory/interfaces.md`

Use this to identify what modules/files are relevant **before** opening source.

### 2) Read the spec (only if a spec ID was given)

If the user provided a spec ID:
- Architecture specs: `Docs/Architecture_Specs/`
- Strategy specs: `Docs/Strategy_Specs/`

If the user provided a description (not a spec ID), skip spec reading.

### 3) Read only relevant source files

Read only the source files needed to implement the feature, guided by `interfaces.md`. Do not browse the entire codebase.

If unsure what to open next, re-check `interfaces.md` before opening more files.

### 4) Ask at most one clarifying question (optional)

Ask **one** targeted question only if acceptance criteria are ambiguous or you must choose between approaches.

### 5) Write the brief (archive old brief first)

Derive a filename slug from the user input:
- If it includes a PR label like `PR K` / `pr-k`, use: `pr-k-<slug>.md`
- If it includes a spec ID like `SPEC-004`, use: `spec-004-<slug>.md`
- Otherwise kebab-case the first ~5 words: `add-latency-tracking.md`

Before writing, archive an existing `.claude/briefs/current.md` if it exists:
- Copy it to `.claude/briefs/archive/<existing-slug>-<YYYY-MM-DD>.md`
- Use the first line (`# Brief: ...`) to derive the `<existing-slug>`.

Then write the brief to both locations:
1. `.claude/briefs/<slug>.md` (permanent named copy)
2. `.claude/briefs/current.md` (overwrite for /implement)

Use this exact format:

```md
# Brief: [Feature name]
**Spec:** [SPEC-XXX or "N/A"]  **Date:** [YYYY-MM-DD]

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

### 6) Print summary

After writing, print:

```text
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

