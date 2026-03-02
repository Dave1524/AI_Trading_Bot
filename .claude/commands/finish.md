You are executing the /finish workflow for PolyScalper AI.

## Your job

Wrap up a completed feature: confirm tests pass, update all project docs, refresh the
interface registry, and archive the brief.

## Steps

### 1. Confirm tests pass

Run:
```bash
make test
```

If tests fail, stop immediately and say:
"Tests failing — fix before running /finish. Do not update docs with a broken implementation."

### 2. Update memory/interfaces.md

Read `.claude/briefs/current.md` to find new and changed interfaces.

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

Move `.claude/briefs/current.md` to `.claude/briefs/archive/YYYY-MM-DD-[feature-name].md`

Replace YYYY-MM-DD with today's date. Use the feature name from the brief title,
lowercased with hyphens (e.g. "latency-observability").

```bash
mv .claude/briefs/current.md .claude/briefs/archive/YYYY-MM-DD-feature-name.md
```

### 7. Print completion checklist

```
/finish complete

✓ Tests passing (make test)
✓ memory/interfaces.md updated
✓ DOC-004 updated
✓ DOC-009 updated
✓ DOC-010 checked
✓ Brief archived → .claude/briefs/archive/[filename]

Ready for next feature. Run /plan-feature <spec-id> to start.
```
