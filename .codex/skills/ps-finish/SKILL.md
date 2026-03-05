---
name: ps-finish
description: PolyScalper workflow (/finish): verify tests pass, update interface registry + project docs, and archive `.claude/briefs/current.md`. Use only when the user explicitly asks to run the finish workflow for this repo.
metadata:
  short-description: Finalize feature (docs + archive)
---

# PolyScalper /finish (Codex Skill)

## Goal

Wrap up a completed feature:
- Confirm tests pass
- Update `memory/interfaces.md`
- Update project docs (`DOC-004`, `DOC-009`, `DOC-010`)
- Archive `.claude/briefs/current.md`

## Workflow

### 1) Confirm tests pass

Run:

```bash
make test
```

If tests fail, stop and say:

> Tests failing — fix before running finish. Do not update docs with a broken implementation.

### 2) Update `memory/interfaces.md`

Read `.claude/briefs/current.md` and collect “New interfaces”.

Append entries to `memory/interfaces.md`. Update both locations if present and accessible:
- Auto-memory: `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`
- In-repo: `memory/interfaces.md`

Append-only rules:
- Do not rewrite existing entries; append only
- If a module has no section yet, add one

Format:
- Functions: `function_name(args) → ReturnType  [YYYY-MM-DD]`
- Endpoints: `GET /api/path → ResponseType  [YYYY-MM-DD]`
- Classes: `ClassName(constructor_args)` with methods indented below

### 3) Update DOC-004 (implementation log)

Append a session entry to `Docs/DOC-004-Development_Plan.md` under the implementation log:

```md
### [YYYY-MM-DD] — [Feature name]
- Spec: [SPEC-XXX or N/A]
- Files modified: [list]
- Files created: [list]
- New interfaces: [list]
- Tests added: [list]
```

### 4) Update DOC-009 (lessons learned)

Append to `Docs/DOC-009-Lessons_Learned.md`:

- If there are genuine new learnings, write short specific bullets under the feature name.
- If nothing new was learned, write:

```md
### [YYYY-MM-DD] — [Feature name]
No new lessons — implementation matched brief.
```

### 5) Check DOC-010 (snag list)

Read `Docs/DOC-010-Snag_List.md`.

If tech debt, deviations, or known issues were discovered during implementation, append them. If nothing to add, skip.

### 6) Archive the brief

Move `.claude/briefs/current.md` to:

- `.claude/briefs/archive/YYYY-MM-DD-feature-name.md`

Where `feature-name` comes from the brief title, lowercased with hyphens.

Example:

```bash
mv .claude/briefs/current.md .claude/briefs/archive/YYYY-MM-DD-feature-name.md
```

### 7) Print completion checklist

Print:

```text
finish complete

✓ Tests passing (make test)
✓ memory/interfaces.md updated
✓ DOC-004 updated
✓ DOC-009 updated
✓ DOC-010 checked
✓ Brief archived → .claude/briefs/archive/[filename]

Ready for next feature. Run plan-feature <spec-id> to start.
```

