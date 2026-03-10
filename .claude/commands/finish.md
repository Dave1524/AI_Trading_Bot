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

### 2. Update memory/interfaces.md

Determine the brief path: if `$ARGUMENTS` ends in `.md`, use that path; otherwise use `.claude/briefs/current.md`.

Read the brief to find new and changed interfaces.

Add them to `memory/interfaces.md`. Update both locations if present:
- Auto-memory: `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`
- In-repo: `memory/interfaces.md` (workspace root)

Find the correct module section and append. Format:
- Functions: `function_name(args) → ReturnType  [YYYY-MM-DD]`
- Endpoints: `GET /api/path → ResponseType  [YYYY-MM-DD]`
- Classes: `ClassName(constructor_args)` with methods indented below

Do not rewrite existing entries. Append only. If a new module has no section yet, add one.

### 3. Update DOC-004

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

### 4. Update DOC-009

Append to `Docs/DOC-009-Lessons_Learned.md`.

If genuine new learnings were discovered (e.g. a gotcha about fakeredis, an import pattern,
an unexpected constraint), write them as short, specific bullets under the feature name.

If nothing new was learned, write:
```
### [YYYY-MM-DD] — [Feature name]
No new lessons — implementation matched brief.
```

### 5. Check DOC-010

Read `Docs/DOC-010-Snag_List.md`.

If any tech debt, deviations, or known issues were discovered during implementation,
append them. If nothing to add, skip.

### 6. Archive the brief

Determine the brief path (named or `current.md`), then detect the track from the brief filename or `# Brief:` heading:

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

- **Named brief** (parallel mode, `$ARGUMENTS` ends in `.md`): move the named file. Do NOT touch `current.md`.
- **Default mode** (no args): move `.claude/briefs/current.md`.

Always use `mv`. The source file must not remain after archiving.

### 7. Print completion checklist

Extract the PR/feature name from the brief's `# Brief:` heading (e.g. "HL-PR-08 Baseline Strategies").

```
/finish complete — [PR name from brief heading]

✓ Tests passing (make test)
✓ memory/interfaces.md updated
✓ DOC-004 updated
✓ DOC-009 updated
✓ DOC-010 checked
✓ Brief archived → .claude/briefs/archive/[filename]

Ready for next feature. Run /plan-feature <spec-id> to start.
```
