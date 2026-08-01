# Cleanup 07 — Trim workflow commands of plugin-duplicated principles

**Spec:** Memory `feedback_claudemd_scope.md` (universal principles live in user-scope
jbuitenhuis `shared` plugin; project files hold only project-specific content)
**Date:** 2026-05-19  **Effort:** small (docs only)

## Context

Cleanup-06 slimmed `CLAUDE.md` from 414 → 138 lines by deferring universal coding
standards to the jbuitenhuis `shared` plugin (`standards.md`, auto-injected at
SessionStart). The same duplication remains in `.claude/commands/{plan-feature,
implement, finish}.md` — they restate SOLID, TDD, verify-before-claim, etc. in
their own words.

Trim the principle restatements; keep every project-specific anchor (BaseAgent
inheritance, risk-gate sanctity, SDK-isolation file paths, Polymarket/HL track
separation, make-target choice, brief contract, slug rules, archive paths). The
automated `rg` checks stay verbatim — they are concrete commands, not principles.

Add a one-line pointer at the top of each command so a reader knows where the
universal rules live in case the plugin ever fails to load.

## Acceptance criteria

1. **One-line plugin pointer** added near the top of each of `plan-feature.md`,
   `implement.md`, `finish.md` (e.g. "Universal coding standards apply — see the
   `shared` plugin's `standards.md`.").

2. **`implement.md` Iron Laws**: condense the 7-item list. Drop / shorten items
   that restate the plugin (verify-before-claim, TDD red→green, generic
   "production-grade architecture"). Keep the project-specific anchors:
   - Spec Supremacy (brief is the contract this cycle)
   - Root Cause First
   - Risk gates are sacred (`system:data_stale`, `hl:kill_switch`,
     circuit breakers — never bypass)
   - BaseAgent inheritance
   - SDK isolation file paths (`src/venues/*/`, `src/redis_layer/`,
     `src/llm/adapters/`) — kept because the plugin doesn't know our layout
   Result: ~10 lines saved.

3. **`plan-feature.md` §5.7 SOLID architecture audit**: drop the five
   S/O/L/I/D principle explanations (~50 lines). Keep:
   - The blocking-gate rule
   - The project-specific SDK / venue examples
   - The exact `## SOLID mapping` table template the brief must emit
   - The exemption list (pure config, migration-only, docs-only, trivial fixes)
   Result: ~30–40 lines saved.

4. **`finish.md` §1c SOLID audit**: keep all the `rg`-based automated checks
   verbatim. Trim the "Manual checks" list: drop the generic items (SRP file
   size, generic DIP-via-Protocols, generic barrel-exports rule). Keep:
   - Domain purity — `src/domain/` free of I/O and SDK imports (project layout)
   - Track separation — no Polymarket `contracts/` in HL code; no HL types
     leaking into Polymarket agents (project rule)
   Result: ~10 lines saved.

5. No behavior change in any command. Trims are pure docs-only — the brief
   contract, gate ordering, file paths, commit/push steps, and completion
   checklists all stay identical.

6. `make lint` clean. `rg -n "single responsibility principle|liskov|interface segregation|open[/-]closed" .claude/commands/` returns nothing (principle names are the plugin's job).

## Files in scope

- `.claude/commands/plan-feature.md`
- `.claude/commands/implement.md`
- `.claude/commands/finish.md`

## Leave untouched

- `.claude/commands/ship.md` — refreshed in Cleanup-06; no duplication.
- `.claude/commands/review.md`, `diagnose.md`, `fix.md`, `e2e.md`, `monitor.md` —
  out of scope for this pass.
- All `Docs/`, `src/`, `tests/`, frontend — docs-only brief.
- `CLAUDE.md` — already trimmed in Cleanup-06.

## Tests

```
make lint
rg -n "single responsibility principle|liskov|interface segregation|open[/-]closed" .claude/commands/
```

## Commit

```
docs(commands): trim workflow commands of plugin-duplicated principles

- plan-feature.md §5.7: drop S/O/L/I/D principle explanations (plugin owns them);
  keep project-specific SDK/venue examples, the `## SOLID mapping` table the brief
  must emit, blocking-gate rule, exemption list.
- implement.md Iron Laws: drop generic verify-before-claim, TDD restatement,
  generic "production-grade architecture"; keep Spec Supremacy, Root Cause First,
  risk-gate sanctity, BaseAgent inheritance, and the SDK-isolation file paths.
- finish.md §1c manual checks: keep all `rg`-based automated checks verbatim;
  drop generic SRP/DIP/barrel-export bullets; keep domain-purity and track-
  separation checks (both load-bearing for our layout).
- One-line plugin pointer added to all three commands so readers know where
  universal coding standards live in case the plugin fails to load.
```
