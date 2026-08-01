# Cleanup 06 — CLAUDE.md slim-down + workflow command refresh

**Spec:** Memory `feedback_claudemd_scope.md` ("CLAUDE.md = project-specific only;
universal/language principles live in user scope")  **Date:** 2026-05-19  **Effort:** medium (docs only)

## Context

Two related doc rewrites are queued in the working tree:

1. **`CLAUDE.md`**: drops from 414 → ~131 lines by removing universal coding-standard
   content that now lives in the user-scope jbuitenhuis `shared` plugin (auto-injected
   at SessionStart). Project-specific content stays: project overview, track boundaries,
   Hyperliquid pipeline notes, critical parameters, Redis schema, contract quick-reference,
   `hl-stack` / `--pipeline-only` operator notes, session workflow table.

2. **`.claude/commands/{plan-feature, implement, finish, ship}.md`**: substantial workflow
   refresh (~1250 line diff total) — clarifies session-record vs full-brief contract,
   adds the `Gate 2.5: /review` step to `/ship`, tightens the plan→implement→finish
   handoff.

This brief lands both together because they are documentation-only and share the same
"workflow + repo conventions" theme. **Must land after cleanup-03** — CLAUDE.md references
`scripts/hl-stack` and `--pipeline-only`, which only exist on disk after cleanup-03.

## Acceptance criteria

1. `CLAUDE.md`:
   - First paragraph notes universal principles live in the jbuitenhuis `shared` plugin
     (no duplication of plugin standards).
   - Project overview, track boundary rules (HL ↮ Polymarket import rules), HL pipeline
     description, critical parameters, Redis schema, contract quick-reference, source
     paths, imports, session workflow table all retained.
   - `scripts/hl-stack`, `--pipeline-only`, and `--fully-decomposed` mentions match the
     scripts that exist after cleanup-03.
   - No dangling references to deleted sections.
   - `rg -n "src/market_data/collector" CLAUDE.md` returns nothing.

2. `.claude/commands/plan-feature.md`, `implement.md`, `finish.md`, `ship.md`:
   - All four command docs apply the working-tree updates verbatim.
   - `ship.md` documents Gate 2.5 (`/review`) and the session-record contract
     (`.claude/briefs/current.md` as a ship session ledger vs the slug brief as the
     canonical spec).
   - No `/<command>` references in the bodies point to files that don't exist under
     `.claude/commands/`.

3. Pre-merge spot checks:
   - `make lint` clean (no Python changes, but quick belt-and-suspenders).
   - `rg -n "Phase 6" CLAUDE.md .claude/commands/` returns nothing.

## Files in scope

- `CLAUDE.md`
- `.claude/commands/plan-feature.md`
- `.claude/commands/implement.md`
- `.claude/commands/finish.md`
- `.claude/commands/ship.md`

## Leave untouched

- All source/test code (covered by cleanup-01..05).
- `.claude/commands/review.md`, `diagnose.md`, `fix.md`, `e2e.md`, `monitor.md` — not in
  the working-tree diff; do not touch.
- Other docs (`Docs/DOC-*`, `Docs/Unified-Agents-Roadmap.md`, etc.) — already up to date.

## Tests

```
make lint
rg -n "Phase 6" CLAUDE.md .claude/commands/
rg -n "src/market_data/collector" CLAUDE.md
```

## Commit

```
docs: slim CLAUDE.md to project-specific content; refresh /ship + /plan-feature workflow

- CLAUDE.md: drop universal coding standards (now in user-scope jbuitenhuis `shared`
  plugin); keep project-specific track boundaries, HL pipeline, Redis schema, contract
  quick-reference, source paths, hl-stack / --pipeline-only operator notes.
- .claude/commands/ship.md: codify Gate 2.5 (/review) and the session-record vs
  full-brief contract; aligns with the actual /ship flow used to land Phase 5.
- .claude/commands/plan-feature.md, implement.md, finish.md: tighten handoff between
  the three sessions; no behavior change in the commands themselves.
```
