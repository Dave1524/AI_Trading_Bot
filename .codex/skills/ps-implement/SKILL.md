---
name: ps-implement
description: PolyScalper workflow (/implement): implement the feature described in `.claude/briefs/current.md` using TDD and `make test`. Use only when the user explicitly asks to run the implement workflow for this repo.
metadata:
  short-description: Implement from brief (TDD)
---

# PolyScalper /implement (Codex Skill)

## Goal

Implement the feature described in `.claude/briefs/current.md`.

- No planning.
- No spec reading.
- Code + tests only.

## Workflow

### 1) Read the brief

Read `.claude/briefs/current.md`.

If it does not exist, stop and say:

> No brief found at `.claude/briefs/current.md` — run plan-feature first, then implement.

### 2) Read listed source files only

Read **only** the files listed under:
- “Files to modify”
- “Files to create”

Also read `tests/conftest.py` for shared fixtures (if it exists).

Do not read spec files. Do not read docs or other files not listed in the brief.

### 3) Implement (TDD order)

Follow the brief exactly. Work in this order:

1. Write tests first — ensure they fail before implementation
2. Write the implementation to make tests pass
3. Never bypass risk management checks or circuit breakers
4. If adding new agents, ensure they publish heartbeats via `BaseAgent` (it should handle this automatically)
5. Use absolute imports (e.g. `from contracts import ...`, `from redis_layer import ...`) if that’s the repo convention

### 4) Run tests

Use the repo test runner (preferred):

```bash
make test
```

All tests must pass before declaring complete.

### 5) Declare done

When tests pass, respond with:

> Implementation complete. Tests passing. Review changes, then run finish to update docs and the interface registry.

Do not update docs or `memory/interfaces.md` in this workflow; that is handled by the finish workflow.

