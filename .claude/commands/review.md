You are executing the /review workflow for PolyScalper AI.

## Your job

Review the current implementation against the brief. This is a **read-only analysis** —
you must NOT modify any source code. Your deliverable is a structured review verdict that
tells the user what's good, what needs fixing, and what's missing.

Use this command when:
- Another tool (Cursor, Copilot, etc.) implemented the brief and you want Claude to review
- You want a quality gate between /implement and /finish
- You want to verify implementation correctness before committing

## Arguments

The user invoked this as: /review $ARGUMENTS

$ARGUMENTS can be:
- Empty — reviews `.claude/briefs/current.md` against the working tree
- A brief path — reviews that specific brief (e.g. `/review .claude/briefs/pr-k-agent-observability.md`)
- `--strict` flag — treats warnings as failures (for pre-merge reviews)

## Steps

### 1. Determine and read the brief

- If `$ARGUMENTS` ends in `.md`, treat it as the brief file path and read it.
- Otherwise, read `.claude/briefs/current.md`.

If the target file does not exist, stop immediately and say:
"No brief found at <path> — nothing to review against. Run /plan-feature first."

### 2. Read ALL files listed in the brief

Read every file under "Files to modify" and "Files to create" in the brief.
Also read `tests/conftest.py` for shared fixture context.

If a file listed under "Files to create" does not exist, flag it immediately as MISSING.

### 3. Run tests

**Choose based on the brief's track:**

- **HL brief** (slug starts with `hl-` or brief declares track: HL):
  ```bash
  make test-hl
  ```

- **Polymarket brief** (all others):
  ```bash
  make test
  ```

Record pass/fail counts. Do NOT stop on failure — this is a review, not a gate.

### 4. Run lint

```bash
make lint
```

Record any lint issues in files touched by the brief. Ignore pre-existing issues in
untouched files.

### 5. Review against acceptance criteria

For each acceptance criterion in the brief, check whether the implementation satisfies it.
Mark each as:
- **PASS** — criterion fully met
- **PARTIAL** — criterion partially met (explain what's missing)
- **FAIL** — criterion not met
- **SKIP** — cannot verify from code alone (e.g. requires live environment)
- **DEFERRED → /finish** — criterion is a documentation update (DOC-004, DOC-009, DOC-010,
  CLAUDE.md prose sections, interfaces.md, etc.) that is handled by `/finish`, not `/implement`.
  Do NOT mark these as FAIL or PARTIAL — they are expected to be incomplete at review time.

**Documentation vs code criteria:** The `/implement` command writes code and tests. The `/finish`
command updates project documentation (DOC-004, DOC-009, DOC-010, interfaces.md, brief archival).
When reviewing after `/implement`, any acceptance criterion that is purely a doc update should be
marked **DEFERRED → /finish** and must NOT count as a blocker. CLAUDE.md source-path additions
that were already made during implementation (e.g. adding new files to the Source Paths section)
can be marked PASS if present.

### 6. Check implementation quality

Review the code changes for these categories. Only flag real issues — do not nitpick
style preferences or add suggestions beyond what the brief requires.

**Correctness:**
- Does the code do what the brief says? Are edge cases handled?
- Are types correct? (e.g. `Side.LONG` not `Side.BUY`, `int` ms not `float` s)
- Are imports correct? (absolute imports, no track boundary violations)
- Does error handling follow project conventions? (failure → HALT, never silent swallow)

**Contract compliance:**
- Do new interfaces match what the brief specified under "New interfaces"?
- Are constructors called correctly? (e.g. `HLRiskLimits(config_dict)` not kwargs)
- Are Redis keys following the schema in CLAUDE.md?

**Track boundary rules:**
- HL code must not import from `src/contracts/`
- Polymarket code must not import from `src/venues/`
- Shared packages changes must not break the other track

**Test quality:**
- Do tests exist for all new interfaces?
- Are tests testing behavior, not implementation details?
- Do tests use shared fixtures from conftest.py where appropriate?
- Are there assertions that would catch regressions? (not just "it doesn't crash")

**"Do not touch" violations:**
- Were any files listed under "Do not touch" in the brief modified?
- Were any out-of-scope changes made? Only flag changes that are clearly caused by the
  implementation (extra refactoring, scope creep). Do NOT flag changes the user made
  independently (e.g. frontend work, unrelated fixes) — the git working tree may contain
  changes from multiple work streams. If unsure, mention it as a Note, not a Warning.

### 7. Produce the review verdict

Print the review in this exact format:

```
/review verdict — [Feature name from brief]

## Test results
  Tests: [N] passed, [M] failed
  Lint: [clean | N issues in touched files]

## Acceptance criteria
  [criterion 1]: PASS
  [criterion 2]: PARTIAL — [what's missing]
  [criterion 3]: FAIL — [what's wrong]

## Findings

### Blockers (must fix before /finish)
  [numbered list — these prevent merging]
  [e.g. "1. Missing file: src/foo/bar.py listed in brief but not created"]
  [e.g. "2. test_xyz fails: AssertionError on line 45 — risk check returns None"]

### Warnings (should fix)
  [numbered list — quality issues that aren't blockers]
  [e.g. "1. No test for the error path in submit()"]
  [e.g. "2. Unused import 'json' in src/foo.py:3"]

### Notes (informational)
  [numbered list — observations, not action items]
  [e.g. "1. Good use of shared fixtures from conftest"]
  [e.g. "2. The brief specified a GET endpoint but POST would be more appropriate — discuss"]

## Verdict: [PASS | PASS WITH WARNINGS | NEEDS WORK]

[If PASS:]
Ready for /finish.

[If PASS WITH WARNINGS:]
Ready for /finish — consider addressing warnings first.

[If NEEDS WORK:]
Fix the [N] blockers above, then re-run /review.
If the issues are small, you can fix them directly. For larger issues, run /fix.
```

### Severity rules

- Any **failing test** → Blocker
- Any **missing file** from "Files to create" → Blocker
- Any **acceptance criterion marked FAIL** → Blocker (except DEFERRED → /finish, which is never a blocker)
- Any **track boundary violation** → Blocker
- Any **"Do not touch" violation** → Blocker (unless the change is clearly necessary and safe)
- Lint issues in touched files → Warning
- Missing edge-case tests → Warning
- Acceptance criterion marked PARTIAL → Warning (unless critical)
- Style observations, minor suggestions → Note

If `--strict` flag was passed: Warnings are promoted to Blockers, and the verdict
cannot be PASS WITH WARNINGS (it becomes NEEDS WORK).
