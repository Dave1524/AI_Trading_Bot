You are executing the /implement workflow for PolyScalper AI.

## Your job

Implement the feature described in `.claude/briefs/current.md`. No planning. No spec reading.
Code and tests only.

## Steps

### 1. Read the brief

Read `.claude/briefs/current.md`.

If it does not exist, stop immediately and say:
"No brief found at .claude/briefs/current.md — run /plan-feature first, then /clear, then /implement."

### 2. Read listed source files only

Read ONLY the files listed under "Files to modify" and "Files to create" in the brief.
Also read `tests/conftest.py` for shared fixtures.

Do NOT read spec files. Do NOT read DOC-004, DOC-009, or DOC-010. Do NOT browse any file
not listed in the brief.

### 3. Implement

Follow the brief exactly. Work in this order:

1. Write tests first (TDD) — they should fail before implementation
2. Write the implementation to make tests pass
3. Never bypass risk management checks or circuit breakers
4. All new agents must publish heartbeats via BaseAgent (it handles this automatically)
5. Use absolute imports: `from contracts import ...`, `from redis_layer import ...`
6. Use `make test` — not raw pytest — to verify (sets PYTHONPATH correctly)

### 4. Run tests

```bash
make test
```

All tests must pass before you declare the implementation complete.

Do not update DOC-004, DOC-009, DOC-010, or memory/interfaces.md.
Those are handled by /finish.

### 5. Declare done

When tests pass, say:
"Implementation complete. Tests passing.

→ Review the changes, then run /finish to update docs and the interface registry."
