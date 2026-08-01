# Brief: PM Loop — Phase 1 (shared roadmap state + `pm-handoff` baton)

**Spec:** N/A (tooling / loop-engineering)  **Date:** 2026-06-26
**Track:** Unified — tooling only, touches no `src/` trading code. Gate = `make lint` + a manual dry-run; no `make test-hl` impact.
**Slug:** pm-loop-phase1-handoff

> Design basis: *Loop Engineering* (Osmani/Steinberger/Cherny, 2026). This brief builds the
> **persistence + discovery + handoff** moves of one loop turn. It deliberately does NOT build
> scheduling (nightly cron) or the clarify gate — those are Phase 2/3. The whole point of Phase 1
> is the smallest thing that gives "hand me the next thing" continuity without changing how Dave builds.

---

## Goal

Give the repo a single, always-current **"where are we / what's next"** state file that the product-manager
loop maintains, and a **`pm-handoff` skill** that runs at the end of every build chain to: (1) record what
just shipped, (2) re-rank the remaining work by **Notion priority × build-logic dependencies × keystone
(edge-gate) alignment**, and (3) emit a ready-to-pick-up **baton** for the next piece of work — a drafted
brief stub plus a paste-ready `/ship` prompt — **advisory only, never auto-started.**

**In scope (Phase 1):**
- `.claude/state/roadmap.md` — the PM's persistent memory (the loop's state file).
- `.claude/skills/pm-handoff/SKILL.md` — discovery + persistence + handoff, invoked manually or as a final step of `/ship` / `/finish`.
- A one-line wire-in note for `/ship` and `/finish` so the skill runs at the end of a chain.

**Explicitly out of scope (later phases — do NOT build here):**
- Nightly/cloud scheduling (Phase 2) and the self-trigger guard.
- A clarify-gate addition to the build chain (Phase 3).
- Any change to live trading code, the engine, or the VPS.
- Auto-starting the next build. The skill STOPS at a recommendation. This is the "open door" (§XI-C) and is a hard requirement, not a default.

---

## Why this shape (the loop-engineering mapping)

| Move (paper) | This brief | Guard against |
|--------------|-----------|---------------|
| **Persistence** | `roadmap.md` survives outside any chat — the agent forgets, the repo doesn't | Amnesiac loop (§VI-B) |
| **Discovery** | skill reads git log + DOC-004 tail + Notion + the just-shipped brief's "Recommended next action" | Blind loop (§VI-D) |
| **Handoff** | emits next brief stub + paste-ready prompt; the human carries the baton | Tangled loop is N/A in Phase 1 (single chain) |
| **Verification** | NOT this skill's job — implementation verification stays in `/ship` gates + the RESEARCH-001 promotion gate. The skill's only "say no" is a **drift flag** (recommended next conflicts with build logic or jumps a prerequisite gate). | Nodding loop (§VI-A) lives in `/ship`, not here |
| **Scheduling** | out of scope — manual trigger in Phase 1 | Manual loop is *accepted* in Phase 1 (Dave is present) |

Skill, not a pasted prompt: discovery logic lives in `SKILL.md` so it's maintained once, not re-explained
every run (the paper's "intent debt", §IV / Appendix A).

---

## Deliverable 1 — `.claude/state/roadmap.md` (the PM's memory)

A single markdown file the skill rewrites each run. It is a **reconciliation view**, not a new tracker:
it pulls priority from Notion, dependency/build-logic from the spec graph, and completion from git/DOC-004.
It does NOT replace Notion (outward-facing priority) or DOC-004 (append-only contract log) — it is the
**live snapshot that sits above both** so Dave never has to reassemble "where are we" by hand.

Structure (the skill creates this on first run if absent):

```markdown
# PM Roadmap State
**Updated:** <ISO datetime>  **By:** pm-handoff (<trigger: manual | /ship | /finish>)
**Last shipped:** <slug> (<commit sha>)
**Keystone check:** <one line — does current Now/Next advance the edge-validation gate? yes/at-risk + why>

## Now (active — at most 1–2)
- **<spec-id / slug>** — <title>
  - source: <Notion link | Docs/...spec> · status: in-progress
  - rationale: <why this is active>

## Next (ranked queue)
| # | spec / slug | title | priority (Notion) | depends-on | blocks | edge-gate? | one-line rationale |
|---|-------------|-------|-------------------|------------|--------|-----------|--------------------|
| 1 | ... | ... | Now/Next/Later | <ids or —> | <ids or —> | needs-backtest / n-a / cleared | ... |

## Recently shipped (last 5)
| date | slug | commit | one-line outcome | unblocked |
|------|------|--------|------------------|-----------|

## Drift / off-track flags (the skill's "say no")
- <empty, or: "Next #1 <x> depends on <y> which is unshipped — recommending <y> first">
- <or: "<strategy spec> is ranked above the harness work that would edge-validate it — keystone says validate first">
```

**Ranking rule the skill applies (in order):**
1. **Build-logic first** — never recommend a spec whose `depends-on` is unshipped; surface the dependency instead.
2. **Keystone alignment** — a strategy/edge spec that has NOT cleared the promotion gate (DSR-Sharpe >1 · PF ≥1.5 net of 12bps · MC ruin ≤1%) ranks **below** the harness/research work that would validate it. Do not rank an unvalidated strategy into "Now."
3. **Notion priority** — within what's unblocked and keystone-consistent, follow the Notion Now/Next/Later order.
4. Ties broken by smallest scope (fastest to earn the next baton).

**Placement / git decision (pre-condition):** put it at `.claude/state/roadmap.md`. For Phase 1 (local, manual,
Dave present) gitignored-or-not doesn't matter. **Flag for Phase 2:** the nightly cloud routine reads via git, so
when Phase 2 lands either (a) un-ignore + commit this file, or (b) have the cron rebuild state from DOC-004 + Notion
directly. Decide then, not now — note it in the skill body.

---

## Deliverable 2 — `.claude/skills/pm-handoff/SKILL.md`

```markdown
---
name: pm-handoff
description: Run at the end of a build chain. Records what shipped, re-ranks remaining work by
  build-logic × keystone × Notion priority, and emits a paste-ready baton for the next piece.
  Advisory only — never starts the next build.
---

## When
- Invoked manually as `/pm-handoff` after a `/ship` / `/finish`, OR
- As the final step of `/ship` and `/finish` (see wire-in).
- (Phase 2: also by the nightly cron — same skill, different trigger.)

## 1. DISCOVERY (read, don't guess)
Read, in one parallel batch:
- `git log --oneline -15` and the diff stat of the most recent commit(s) since `roadmap.md`'s **Updated** stamp.
- Last 30 lines of `Docs/DOC-004-Development_Plan.md`.
- The just-finished brief's **Product Owner Summary → Recommended next action** (in `.claude/briefs/current.md` or the named brief), if present.
- The Notion roadmap (AI Trading Bot — Roadmap, Now/Next/Later) via Notion MCP `notion-fetch`. If the connector is unavailable, note it and proceed from local sources only — do NOT fail.
- The existing `.claude/state/roadmap.md` (if any).

## 2. PERSISTENCE (rewrite the state file)
Rewrite `.claude/state/roadmap.md`:
- Move the shipped slug to **Recently shipped** (keep last 5), with its commit + one-line outcome + what it unblocked.
- Re-rank the **Next** queue using the ranking rule (build-logic → keystone → Notion priority → smallest scope).
- Update **Now** and the **Keystone check** line.
- Fill **Drift / off-track flags** — this is the skill's only "say no": flag if the top recommendation jumps an
  unshipped dependency, or ranks an unvalidated strategy ahead of the work that would edge-validate it.

## 3. HANDOFF (emit the baton)
For the **#1 ranked Next** item:
- Draft a brief **stub** to `.claude/briefs/<next-slug>.md` (title, source link, one-paragraph goal, depends-on,
  edge-gate status). A stub — NOT a full brief; `/ship`/`/plan-feature` fills the rest.
- Print a **paste-ready prompt**: `` /ship <spec-id-or-"describe…"> `` with a one-line "why this next".
- If a Notion task for it doesn't exist and the connector is up, optionally create a Notion page (status: Planned) and link it in the stub. If unsure, skip and say so.

## 4. STOP (the open door — hard requirement)
Do NOT invoke `/ship`, `/plan-feature`, or any build step. Print the recommendation + the drift flags and stop.
The human reads the one-line rationale, then chooses to paste the prompt (usually in a fresh session). The pause
is the feature, not a missing automation (§XI-C / §VIII cognitive surrender).

## Output (print)
```
PM handoff — <shipped slug> done (<commit>)

Roadmap state: .claude/state/roadmap.md updated

Recommended next: <spec/slug> — <one-line why>
  Baton: .claude/briefs/<next-slug>.md (stub)
  Paste to start:  /ship <arg>

Drift flags: <none | list>
On keystone: <yes — advances edge gate | at-risk — …>
```
```

---

## Wire-in (minimal, one step each)

- **`/ship`**: after "Completion" (§7), add a final **"Phase 4: Handoff"** that invokes the `pm-handoff` skill. Non-blocking — runs after the ship report, never gates it.
- **`/finish`**: after §7 Product Owner Summary, add a one-line "run `pm-handoff`" step (so the baton is produced whether Dave uses the full `/ship` or just `/finish`).
- Keep `pm-handoff` a standalone skill so the Phase-2 nightly cron can call the **same** skill — one brain, two triggers.

---

## Acceptance criteria

- [ ] `.claude/state/roadmap.md` exists with the four sections (Now / Next ranked table / Recently shipped / Drift flags) and a Keystone-check line.
- [ ] `.claude/skills/pm-handoff/SKILL.md` exists and documents the 4 steps (discovery → persistence → handoff → STOP).
- [ ] The skill **never** invokes a build step — verified by reading the skill body (the STOP section is explicit).
- [ ] The ranking rule encodes build-logic-first and keystone-before-Notion-priority.
- [ ] Notion-unavailable path degrades gracefully (proceeds from local sources, does not fail).
- [ ] `/ship` and `/finish` each carry a one-step wire-in that calls the skill at the end, non-blocking.
- [ ] A manual dry-run: run the skill once against current repo state; it produces a populated `roadmap.md` + a sensible next-recommendation + paste-ready prompt.

## Verification checklist (for human + /review)
- [ ] No `src/` files touched; `make lint` clean.
- [ ] Dry-run output reviewed by Dave: is the #1 recommendation actually the right next thing? (the judgment the loop is built to surface, not replace)
- [ ] STOP behavior confirmed — skill ends at a recommendation, no build auto-starts.

## Files to create
- `.claude/state/roadmap.md` (seed/template; skill rewrites it)
- `.claude/skills/pm-handoff/SKILL.md`

## Files to modify
- `.claude/commands/ship.md` (add non-blocking Phase 4 handoff step)
- `.claude/commands/finish.md` (add one-line handoff step after §7)

## Files to delete
None.

## Do not touch
- Any `src/` code, the engine, the VPS, Notion priority *ordering* (read-only — the skill mirrors Notion, never re-prioritizes it upstream).
- The promotion gate / edge-validation logic — the skill *reads* gate status, never decides it.

## Pre-conditions / notes
- Phase-1 trigger is manual (or end-of-chain). Scheduling is Phase 2 by design.
- `roadmap.md` git-tracking decision is deferred to Phase 2 (noted in the skill body).
- The skill is advisory by hard contract; if a future phase wants more autonomy, that's a separate, explicitly-approved brief — the default stays "propose, don't start."
```
