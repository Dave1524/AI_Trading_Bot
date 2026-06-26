---
name: pm-handoff
description: Run at the end of a build chain (after /ship or /finish), or standalone as /pm-handoff.
  Records what just shipped, closes the matching Notion Task Inbox tasks, re-ranks remaining work by
  build-logic dependencies, keystone (edge-gate) alignment, and Notion priority, then emits a
  paste-ready baton for the next piece of work.
  ADVISORY ONLY — it never starts the next build. The pause where the human picks up the baton is the feature.
---

# pm-handoff — the product-manager baton skill

This skill is the **discovery + persistence + task-closing + handoff** moves of one loop turn (Loop Engineering, 2026).
It does NOT verify the code that just shipped — that lives in `/ship`'s gates and the RESEARCH-001 promotion
gate. Its only "say no" is a **drift flag**: warning when the next-recommended work jumps an unshipped
dependency or ranks an unvalidated strategy ahead of the work that would edge-validate it.

One brain, many triggers: this same skill is what a future nightly cron (Phase 2) will call. Keep the logic
here, never in a pasted prompt or a cron job body.

## When to run
- Manually as `/pm-handoff` after a `/ship` / `/finish`.
- As the final, non-blocking step of `/ship` (Phase 4) and `/finish` (after the Product Owner Summary).
- (Phase 2, not yet built: a nightly cron — same skill, `trigger: cron`.)

## State file
The skill's memory is `.claude/state/roadmap.md`. The agent forgets between sessions; this file does not.
It is a **reconciliation view above** Notion (priority) and DOC-004 (append-only contract log) — it replaces
neither. Create it from the template below on first run if absent.

> **Git-tracking decision (deferred to Phase 2):** for Phase 1 (local, manual, Dave present) it does not
> matter whether `.claude/state/roadmap.md` is committed. When the Phase-2 nightly cloud routine lands, the
> cron reads via git — at that point either un-ignore + commit this file, or have the cron rebuild state from
> DOC-004 + Notion directly. Decide then.

## Step 1 — DISCOVERY (read, do not guess)
Read, in one parallel batch:
- `git log --oneline -15`, plus the diff stat of commits since `roadmap.md`'s **Updated** stamp (or last 1–2 if the file is new).
- Last 30 lines of `Docs/DOC-004-Development_Plan.md`.
- The just-finished brief's **Product Owner Summary → Recommended next action**, if present (in the named brief or `.claude/briefs/current.md`).
- The Notion roadmap ("AI Trading Bot — Roadmap (Now/Next/Later/Parked)") via Notion MCP `notion-fetch` / `notion-search`. **If the connector is unavailable, note "Notion offline — ranked from local sources only" and proceed. Do NOT fail.**
- The **Task Inbox** tasks matching the shipped slug — `notion-search` the slug (tasks carry it in their `Notes`, e.g. "Brief: <slug>"). This is the granular feature/sub-task tracking that Step 2.5 closes; it lives in a *different* Notion object (the "Task Inbox" database) than the Roadmap page, which is why early runs left it stale. Connector down → skip; Step 2.5 is failure-safe.
- The existing `.claude/state/roadmap.md`.

## Step 2 — PERSISTENCE (rewrite the state file)
Rewrite `.claude/state/roadmap.md` from the template:
- Move the just-shipped slug into **Recently shipped** (keep the last 5), with commit, a one-line outcome, and what it unblocked.
- Re-rank the **Next** queue with the ranking rule below.
- Refresh **Now** and the **Keystone check** line.
- Fill **Drift / off-track flags** — the skill's only veto (see Step 4 — say no).

### Ranking rule (apply in this order)
1. **Build-logic first.** Never rank a spec whose `depends-on` is unshipped above that dependency — surface the dependency instead.
2. **Keystone alignment.** A strategy / edge spec that has NOT cleared the promotion gate
   (DSR-implied Sharpe >1 @95% · Profit Factor ≥1.5 net of 12 bps · MC trade-shuffle ruin ≤1%) ranks
   **below** the harness / research work that would validate it. Never rank an unvalidated strategy into **Now**.
3. **Notion priority.** Within what is unblocked and keystone-consistent, follow the Notion Now/Next/Later order.
4. **Tie-break:** smallest scope first (earn the next baton fastest).

## Step 2.5 — CLOSE SHIPPED TASKS (Notion Task Inbox — the loop-closer)
The Roadmap *page* (Step 1) is prose priority; the granular feature/sub-task tracking lives in a
**separate Task Inbox database** (the "Task Inbox" data source under "Vantage Point — Operating
System"). The original skill only *created* forward tasks (Step 3) and never *closed* finished ones —
that asymmetry is exactly what let completed work pile up as "Planned." Close the loop:

1. `notion-search` the Task Inbox for the shipped brief **slug** — tasks carry it in their `Notes`
   (e.g. "Brief: research-factory-phase0-data-conditioning-parity") and/or the feature title.
2. For the matched **Feature** and each of its **Sub-item** tasks (Project = "AI Trading Bot"), set
   `Status = "Done"` via `notion-update-page` (`command: update_properties`, `{"Status": "Done"}`).
3. Bump the parent **Epic** to `Status = "In progress"` if it is still "Planned" — **never** mark an
   Epic "Done" from a single phase; later DEV-sprints remain.
4. Valid `Status` values (confirm against the data-source schema first): `Planned · Inbox ·
   In progress · Blocked · Done · Parked`.
5. **Verify the write landed:** re-`notion-fetch` one updated task and confirm `Status` actually
   flipped before reporting it closed — writes have appeared to succeed without changing anything.

**Tooling note (do not relearn the hard way):** use `notion-search` + `notion-update-page` only.
`notion-query-data-sources` (SQL) requires a Notion Business plan and returns HTTP 400 on this
workspace.

**Failure-safe — never block the handoff over board sync:**
- Connector down, or no task matches the slug → note `Task Inbox: no match for <slug> — closed nothing`
  and proceed to Step 3.
- An ambiguous slug matching **multiple** features → list them, close **none**, flag for the human.
  Never guess which feature the ship satisfied.
- This step only ever advances tasks for the slug that just shipped (Feature/Sub-items → Done, Epic →
  In progress). It never edits unrelated tasks and never deletes anything.

## Step 3 — HANDOFF (emit the baton)
For the **#1 ranked Next** item:
- Draft a brief **stub** to `.claude/briefs/<next-slug>.md` — title, source link (Notion / `Docs/...`), a
  one-paragraph goal, `depends-on`, and edge-gate status. A STUB, not a full brief; `/ship` / `/plan-feature`
  fills the rest. If a stub for that slug already exists, leave it and point at it.
- Print a **paste-ready prompt**: `/ship <spec-id-or-"short description">` with a one-line "why this next".
- Optionally, if no Notion task exists for it and the connector is up, create a Notion page (status: Planned)
  and link it in the stub. If unsure, skip and say so — never guess a Notion id.

## Step 4 — STOP (the open door — HARD requirement)
Do **not** invoke `/ship`, `/plan-feature`, `/implement`, or any build step. Print the recommendation and the
drift flags, then stop. The human reads the one-line rationale and chooses whether to paste the prompt (usually
in a fresh session). The pause IS the design — it is where judgment stays with the engineer, not a missing
automation. If a future phase wants more autonomy than this, that is a separate, explicitly-approved change;
the default stays **propose, don't start.**

## Output (print this)
```
PM handoff — <shipped slug> done (<commit>)

Roadmap state: .claude/state/roadmap.md updated
Notion Task Inbox: <N> closed for <slug> (feature + sub-items → Done; epic → In progress)  | no match — nothing closed

Recommended next: <spec/slug> — <one-line why>
  Baton:  .claude/briefs/<next-slug>.md (stub)
  Paste to start:  /ship <arg>

Drift flags: <none | list>
On keystone: <yes — advances edge gate | at-risk — …>
```

## roadmap.md template
```markdown
# PM Roadmap State
**Updated:** <ISO datetime>  **By:** pm-handoff (<manual | /ship | /finish | cron>)
**Last shipped:** <slug> (<commit sha>)
**Keystone check:** <one line — does current Now/Next advance edge validation? yes / at-risk + why>

## Now (active — at most 1–2)
- **<spec-id / slug>** — <title>
  - source: <Notion link | Docs/...> · status: in-progress
  - rationale: <why active>

## Next (ranked queue)
| # | spec / slug | title | priority | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|----------|------------|--------|-----------|--------------------|
| 1 |  |  | Now/Next/Later | — | — | needs-backtest / n-a / cleared |  |

## Recently shipped (last 5)
| date | slug | commit | outcome | unblocked |
|------|------|--------|---------|-----------|

## Drift / off-track flags
- <none, or: "Next #1 depends on <y> which is unshipped — recommend <y> first">
```
