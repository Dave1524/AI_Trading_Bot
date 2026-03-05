You are executing the /implement workflow for PolyScalper AI.

## Your job

Implement the feature described in a brief file. No planning. No spec reading.
Code and tests only.

## Parallel-agent support

`/implement` accepts an optional brief path argument:
- `/implement` (no args) — reads `.claude/briefs/current.md` (single-agent default)
- `/implement .claude/briefs/hl-pr-11-timestamps-clock.md` — reads the named brief directly

Use the named-brief form when multiple Claude instances are working in parallel so each
instance operates on its own brief without touching `current.md`.

## Steps

### 1. Determine and read the brief

- If `$ARGUMENTS` ends in `.md`, treat it as the brief file path and read it.
- Otherwise, read `.claude/briefs/current.md`.

If the target file does not exist, stop immediately and say:
"No brief found at <path> — run /plan-feature first, then /clear, then /implement [path]."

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
6. Use the correct test command (see §4) — never raw pytest; the make targets set PYTHONPATH correctly

### 4. Run tests

**Choose the test command based on the brief's track:**

- **HL brief** (brief filename starts with `hl-` or brief declares track: HL):
  ```bash
  make test-hl
  ```
  Runs only `tests/unit/test_hl_*.py`. Fast; does not run the Polymarket suite.

- **Polymarket brief** (all other briefs):
  ```bash
  make test
  ```
  Runs unit + integration, parallel, no slow e2e.

All targeted tests must pass before you declare the implementation complete.
Do not run `make test` for HL briefs — it runs ~900 Polymarket tests unnecessarily.

Do not update DOC-004, DOC-009, DOC-010, or memory/interfaces.md.
Those are handled by /finish.

### 5. Declare done

When tests pass, say:
"Implementation complete. Tests passing.

→ Review the changes, then run /finish to update docs and the interface registry."
