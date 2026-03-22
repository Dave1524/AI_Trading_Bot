You are executing the /finish workflow for PolyScalper AI.

## Your job

Wrap up a completed feature: confirm tests pass, update all project docs, refresh the
interface registry, and archive the brief.

## Parallel-agent support

`/finish` accepts an optional brief path argument:
- `/finish` (no args) — uses `.claude/briefs/current.md` (single-agent default)
- `/finish .claude/briefs/hl-pr-11-timestamps-clock.md` — uses the named brief directly

Use the named-brief form when multiple Claude instances are working in parallel.
The named brief is archived to `.claude/briefs/archive/` after docs are updated;
`current.md` is NOT touched when a named brief path is given.

## Steps

### 1. Confirm tests pass

Run:
```bash
make test
```

If tests fail, stop immediately and say:
"Tests failing — fix before running /finish. Do not update docs with a broken implementation."

### 2. Parallel read — brief + doc tails

Determine the brief path: if `$ARGUMENTS` ends in `.md`, use that path; otherwise use `.claude/briefs/current.md`.

In a **single parallel batch**, read:
- The brief (full — it is small)
- Last 40 lines of `memory/interfaces.md` (to confirm append point)
- Last 30 lines of `Docs/DOC-004-Development_Plan.md`
- Last 30 lines of `Docs/DOC-009-Lessons_Learned.md`

Only read `Docs/DOC-010-Snag_List.md` if the brief contains a `## Snags` or `## Tech Debt` section.

Use `tail -n N <file>` via Bash to read only the tail of large files.

### 3. Update memory/interfaces.md

From the brief, extract new and changed interfaces.

If there are none, skip this step entirely.

Otherwise append to `memory/interfaces.md` (in-repo: `memory/interfaces.md`).
Format:
- Functions: `function_name(args) → ReturnType  [YYYY-MM-DD]`
- Endpoints: `GET /api/path → ResponseType  [YYYY-MM-DD]`
- Classes: `ClassName(constructor_args)` with methods indented below

Do not rewrite existing entries. Append only. If a new module has no section yet, add one.

After writing the in-repo file, sync to auto-memory with one Bash command:
```bash
cp memory/interfaces.md /Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md
```

### 4. Update DOC-004

Append a session entry to `Docs/DOC-004-Development_Plan.md` under the implementation log.

Use this format:
```
### [YYYY-MM-DD] — [Feature name]
- Spec: [SPEC-XXX or N/A]
- Files modified: [list]
- Files created: [list]
- New interfaces: [list]
- Tests added: [list]
```

### 5. Update DOC-009

Append to `Docs/DOC-009-Lessons_Learned.md`.

If genuine new learnings were discovered (e.g. a gotcha about fakeredis, an import pattern,
an unexpected constraint), write them as short, specific bullets under the feature name.

If nothing new was learned, write:
```
### [YYYY-MM-DD] — [Feature name]
No new lessons — implementation matched brief.
```

### 6. Update DOC-010 (conditional)

Only do this step if you read DOC-010 in step 2 (i.e. the brief had a Snags/Tech Debt section).

Append the flagged items. If nothing to add, skip entirely.

### 7. Archive the brief

Detect the track from the brief filename or `# Brief:` heading:

- **HL brief** (filename or slug starts with `hl-`):
  ```bash
  mv <brief-path> .claude/briefs/Hyperliquid/briefs/Archive/YYYY-MM-DD-[feature-name].md
  ```
- **Polymarket brief** (all others):
  ```bash
  mv <brief-path> .claude/briefs/Polymarket/archive/YYYY-MM-DD-[feature-name].md
  ```

Replace YYYY-MM-DD with today's date. Use the feature name from the brief title,
lowercased with hyphens (e.g. "hl-pr-11-timestamps-clock").

- **Named brief** (parallel mode): move the named file. Do NOT touch `current.md`.
- **Default mode** (no args): move `.claude/briefs/current.md`.

Always use `mv`. The source file must not remain after archiving.

### 8. Commit and push

Stage all files changed by this feature (implementation + docs + archived brief) and commit.

**Commit message format:**
```
feat: [feature name from brief heading]

[1-2 sentence summary of what was implemented]

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
```

Use `git add` with specific file paths — do NOT use `git add -A` or `git add .` to avoid
accidentally staging unrelated changes or secrets. Stage:
- All files listed under "Files to modify" and "Files to create" in the brief
- The doc files updated in steps 3-6 (interfaces.md, DOC-004, DOC-009, optionally DOC-010)
- The archived brief destination (not the old path — it was `mv`'d)
- CLAUDE.md if it was updated

After committing, push to the current branch:
```bash
git push origin HEAD
```

If the push fails because the branch doesn't have an upstream, use:
```bash
git push -u origin HEAD
```

### 9. Print completion checklist

Extract the PR/feature name from the brief's `# Brief:` heading (e.g. "HL-PR-08 Baseline Strategies").

```
/finish complete — [PR name from brief heading]

✓ Tests passing (make test)
✓ memory/interfaces.md updated (or skipped — no new interfaces)
✓ DOC-004 updated
✓ DOC-009 updated
✓ DOC-010 checked (or skipped — no snags flagged)
✓ Brief archived → .claude/briefs/archive/[filename]
✓ Committed and pushed to [branch name]

Ready for next feature. Run /plan-feature <spec-id> to start.
```
