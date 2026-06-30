---
description: Write an implementation-ready brief to .claude/briefs (PolyScalper AI)
---

You are executing the **/plan-feature** workflow for **PolyScalper AI** (this repo).
Align with `CLAUDE.md` and the brief contract consumed by `/implement`.

> Universal coding standards (SOLID, TDD, communication, git hygiene) live in the
> user-scope jbuitenhuis `shared` plugin (`standards.md`, auto-injected at
> SessionStart). This file holds **project-specific** workflow only.

## Your job

Produce `.claude/briefs/current.md` **and** a permanent named `.claude/briefs/<slug>.md`
— a dense, implementation-ready brief that `/implement` can execute without
re-reading specs or browsing the codebase.

## Arguments

The user invoked this as: `/plan-feature $ARGUMENTS`

The argument may be:
- A **spec id** (`SPEC-001`–`SPEC-008`, `STRAT-001`–`STRAT-005`, `RESEARCH-NNN`) → read the
  matching file under `Docs/Architecture_Specs/`, `Docs/Strategy_Specs/`, or `Docs/Research_Specs/`.
- A **PR / sprint label** (e.g. `pr-unified-agents-04`, `hl-pr-11-timestamps-clock`)
  → use as slug verbatim; read the matching design doc under `Docs/` if present.
- A **freeform feature description** → use as the goal; do a minimal, targeted code read.

## Steps

### 1. Read `memory/interfaces.md` first

Always start by reading the interface registry — in this order, fall back if missing:

1. `/Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md`
2. In-repo `memory/interfaces.md`

It tells you which agents, adapters, library exports, Redis stream/key contracts, and
REST/WS endpoints already exist — without grepping the codebase. **This is the first
stop, not the codebase.**

### 2. Read the spec or design doc (if applicable)

| Argument type | Read |
|---|---|
| `SPEC-NNN` | `Docs/Architecture_Specs/SPEC-NNN-<name>.md` |
| `STRAT-NNN` | `Docs/Strategy_Specs/STRAT-NNN-<name>.md` |
| `RESEARCH-NNN` | `Docs/Research_Specs/RESEARCH-NNN-<name>.md` (current direction — meta-labeling factory) |
| `pr-unified-agents-NN` | `Docs/PR-Unified-Agents-NN-<name>.md` if present |
| `hl-pr-NN-...` | `Docs/Hyperliquid/` if present, plus `Docs/HL-Architecture.md` |
| Freeform description | Skip — use as goal |

### 3. Read source files (minimal, targeted)

Open only the files you need to name acceptance criteria, modify lists, and interface
signatures. Do **not** browse the whole repo. If `interfaces.md` gives you the answer,
do not re-read the source.

### 4. Ask one clarifying question (only if blocked)

If acceptance criteria are ambiguous or two implementation approaches conflict in
load-bearing ways, ask **one** targeted question. Otherwise skip this step.

### 4.5. Capture the Notion task link

The brief carries the Notion task it implements so `/implement` can mark it
In progress and `/finish` can auto-close it. Resolve the link in this order:

1. **The argument is a Notion URL** (`app.notion.com` / `notion.so`) → use it
   verbatim as the brief's `**Notion:**` field.
2. **A Notion URL appears anywhere in the user's request** → use it.
3. **Otherwise** → leave the field as `N/A`. Do **not** search the Notion workspace
   for a matching task or invent a link — a wrong id would later close the wrong
   task on `/finish`. A missing link simply means the Notion-sync steps no-op.

When you do have a URL, `notion-fetch` it once to confirm it resolves and to copy the
exact task title into the brief (a quick sanity check that the id is real). If it
fails to resolve, record `N/A` and note that the link was unverified.

### 4.7. Decide the isolation tier (stamp it in the brief)

Every brief declares one isolation tier so `/implement` knows whether to branch. The
mechanics live in `scripts/` and are shared with Codex / any other agent — see
`Docs/DOC-011-Branch-PR-Worktree-Workflow.md`. Default to **branch**.

| Tier | Pick it when | `/implement` does |
|---|---|---|
| `inline` | docs-only / config-only / single-file / no `src/` change (a quick fix) | stays on master, commits direct |
| `branch` *(default)* | any normal brief-backed change, single session | `scripts/start_brief.sh <slug>` → feature branch → PR |
| `worktree` | a concurrent agent/session shares this path, parallel agents, or master must stay runnable | `scripts/new_worktree.sh <slug>` → `.worktrees/<slug>` |

Stamp the choice into the brief header `**Isolation:**` field (step 7). When unsure,
`branch` is correct — it gives a proper PR at no extra cost.

### 5. Archive existing `current.md`

Before writing the new brief:

- **Parallel-agent safety:** if `.claude/briefs/<slug>.md` already exists for the new
  slug, **do not** move or overwrite the named file. Only refresh `current.md` if this
  instance owns that slug.
- If `.claude/briefs/current.md` exists and the new slug does **not** match the active
  brief's slug, **move** (not copy) the old `current.md` to the right archive directory.

**Archive directory by track** — **HL is the default** (active track). A brief is Polymarket
only if it explicitly declares `Track: Polymarket` or its slug/heading names Polymarket.

- HL brief (default — slug starts with `hl-` / `research-`, or any brief not declared Polymarket):
  ```
  mv .claude/briefs/current.md .claude/briefs/Hyperliquid/briefs/Archive/YYYY-MM-DD-<derived-name>.md
  ```
- Polymarket brief (explicit only):
  ```
  mv .claude/briefs/current.md .claude/briefs/Polymarket/archive/YYYY-MM-DD-<derived-name>.md
  ```

Derive `<derived-name>` from the first heading line of the old file (kebab-case).
Use today's date for `YYYY-MM-DD`. Always use `mv`, never Read+Write — the source
file must not remain after archiving.

### 5.5. Schema audit — confirm every referenced data contract exists

Before writing the brief, **audit every Redis stream / key / SQLite table reference
against the codebase**. Hallucinated stream names and column names are a recurring
failure mode: an inattentive pass produces code that crashes at first read because
the planner invented `hl:signals:foo:status`, `trade_log` columns, or
`system:circuit_*` keys that don't exist.

Run this audit against the **final draft** of the brief (Acceptance criteria, Files
to modify, Files to create, New interfaces, Pre-conditions sections):

1. **Extract every Redis key/stream pattern** from the draft (e.g. `hl:stream:*`,
   `hl:features:*:latest`, `cycle:ta_ready`, `system:data_stale`,
   `trade:log:<id>`) and every `table.column` SQLite reference.

2. **For each referenced key/stream pattern, grep the codebase:**
   ```bash
   rg -n '"hl:stream:|"hl:features:|"hl:signals:|"hl:risk_approved:|"cycle:|"system:' src/ --glob '!**/__pycache__/**'
   rg -n 'CREATE TABLE|ALTER TABLE' src/storage/ scripts/ --glob '*.py' --glob '*.sql'
   ```

3. **Compare** the brief's references against the accumulated set. For every
   key/stream/column referenced by the brief that is not in the codebase or the
   brief's own "Files to create" list, **fail the brief draft** with an explicit
   error of the form:

   > `redis key "<key>" not found in src/ — checked rg patterns up to <YYYY-MM-DD>`

   Do **not** write `current.md` or the named brief while any such error exists.
   Report the full list of missing references and either (a) ask which existing
   key/stream/column to use, (b) propose creating the new contract as part of the
   brief's "Files to create" / "New interfaces" section, or (c) have the user
   confirm that a not-yet-merged PR introduces it.

4. **If the brief proposes a new key/stream/table itself**, that contract does not
   need to exist yet — the brief's own "Files to create" + "New interfaces" is the
   source of truth. In that case, confirm in writing that the brief lists the new
   contract explicitly.

5. **If the schema audit passes**, continue to step 5.7. If not, loop back to step 3
   (re-read source files / fix the draft) before emitting anything.

**Rationale:** catches a class of rework before `/implement` starts writing failing
tests against non-existent Redis keys or DB columns. Small prompt cost, high payoff.

### 5.7. SOLID architecture audit (production-grade gate)

The plugin establishes SOLID as a baseline. This step adds the **project-specific
red flags** and forces the brief to emit a `## SOLID mapping` table.

This is a **blocking gate** — do not proceed to step 6 if any of these violations
exist in the proposed design:

- A call site in "Files to modify" would `import` a third-party SDK directly
  (`py_clob_client`, `hyperliquid`, `openai`, `requests` against exchange URLs,
  raw `redis`). Fix: route through an interface in `src/domain/` (or a
  `_protocols.py` module) with the adapter under `src/venues/*/`,
  `src/redis_layer/`, or `src/llm/adapters/`.
- An agent uses `if isinstance(x, HLAdapter)` or `if venue == 'polymarket'` to
  switch behavior. Fix: push the variation behind a `Protocol`.
- "To add venue X / strategy X / LLM provider X, change files A, B, C." Fix:
  the only change should be a new adapter + one factory registration.
- A proposed `Protocol` has 8+ methods. Split by consumer need — the existing
  pattern is `MarketListSource` / `SignalSource` / `RiskSource` /
  `ExecutionAdapter`.
- A new file mixes WS reconnect + payload parsing + domain conversion + stream
  writing in one place. Split into `ws_client.py`, `feed_parser.py`,
  `stream_writer.py` (or the equivalent for non-WS work).

**Output format** — add a `## SOLID mapping` section to the brief (between the
acceptance criteria and files sections) documenting how each principle is satisfied:

```markdown
## SOLID mapping

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | [what has one job] | [file] |
| O — OCP | [what's extensible without modification] | [file] |
| L — LSP | [what's substitutable] | [Protocol / ABC] |
| I — ISP | [interface is focused on X] | [_protocols.py / domain] |
| D — DIP | [call sites depend on interface, not SDK] | [interface + adapter] |
```

**Exemptions**: pure config changes, migration-only briefs, docs-only briefs, and
trivial single-file fixes are exempt from the full SOLID audit. Note the exemption
in the brief.

### 6. Write the brief to two files

1. `.claude/briefs/<slug>.md` — canonical named copy (the source of truth for the
   `/implement <path>` parallel-agent variant).
2. `.claude/briefs/current.md` — same content, for the default `/implement` flow.

**Slug rules:**

- Spec id like `SPEC-004` → `spec-004-<topic>.md`.
- HL PR id like `hl-pr-11-timestamps-clock` → use as slug verbatim.
- Unified-agents PR like `pr-unified-agents-04-hl-risk-executor` → use as slug verbatim.
- Otherwise kebab-case the **first 5 words** of the description.

### 7. Use this exact template

```markdown
# Brief: [Feature name]
**Spec:** [SPEC-XXX, RESEARCH-NNN, PR id, or "N/A"]  **Track:** [HL | Polymarket]  **Date:** [YYYY-MM-DD]
**Notion:** [task/feature page URL from step 4.5, or "N/A"]
**Isolation:** [inline | branch | worktree — from step 4.7; default branch]  **Slug:** [filename without .md = branch name]

## Acceptance criteria
[Verbatim or bullet list — testable, specific. No paraphrasing.]

## SOLID mapping
[How each SOLID principle is satisfied. "Exempt — [reason]" for config/docs/trivial briefs.]

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | | |
| O — OCP | | |
| L — LSP | | |
| I — ISP | | |
| D — DIP | | |

## Architecture layer map
[Which layer each new/modified file belongs to. Verify dependency arrows point inward.]

| File | Layer | Depends on |
|---|---|---|
| [path] | transport / agent / interface / adapter | [interface or nothing] |

## Files to modify
- src/path/to/file.py — specific change (add function X, extend class Y, update type Z)

## Files to create
- src/path/to/new.py — purpose / what it contains
- tests/unit/test_xxx.py — what it tests

## New interfaces
[Functions, agent classes, adapters, Redis stream/key contracts, REST/WS endpoints —
types and signatures. "None" if N/A.]

```python
class HLSignalSource(Protocol):
    def latest(self, symbol: str) -> Signal | None: ...
```

## Implementation order
[Bottom-up: domain types/Protocol → adapter → factory/source → agent → script. Each
step independently testable.]

## Test plan
- unit: `make test-hl` (HL is the default track; Polymarket briefs use `make test-unit`) —
  scope (mock SDK, assert fields populated)
- integration: `make test-integration` — verify end-to-end flow with fakeredis
- harness (strategy/edge briefs only): `python scripts/run_backtest.py --strategy <id> --source yahoo|archive`
  — prove net-of-fee edge on the backtest harness, not just live paper; state the expected
  net-R / promotion-gate result (DSR>1 · PF≥1.3 net of 12bps · ruin≤1%) as an acceptance
  criterion. Code-only briefs omit this.
- e2e: only if the brief touches the full pipeline; document the exact target

## Documentation updates
- [e.g. append entry to `memory/interfaces.md` for any new public interface — "None" if N/A]
- [DOC-004 implementation log entry on /finish]
- [DOC-009 lessons learned — only if genuinely new]
- [DOC-010 snag list — only if the brief surfaces or resolves snags]
- [Notion task auto-closed to Done on /finish if the `**Notion:**` link is set — "N/A" otherwise]

## Do not touch
[Explicit out-of-scope modules. Include: "No SDK imports outside src/venues/*/,
src/redis_layer/, or src/llm/adapters/." Include: "No mixing of HL and Polymarket
types outside src/domain/."]

## Pre-conditions / notes
[Assumptions, schema state already shipped, env vars, design rationale, pattern
citations. Confirm Redis keys / streams / DB columns referenced exist or are created
in this brief.]
```

**Iron Law reminder:** PolyScalper is TDD-first and verification-before-completion.
Every brief must include a test plan that produces evidence, not just "should work".

**Interface registry rule:** Any new public interface (agent class, adapter, library
export, Redis stream/key contract, REST/WS endpoint) MUST also be appended to
`memory/interfaces.md` with an ISO date stamp as part of `/finish`. Note this in the
brief's Documentation Updates section.

### 8. Print summary

```
Brief written to:
  .claude/briefs/<slug>.md  (permanent)
  .claude/briefs/current.md (for default /implement)

Track: [Polymarket | HL]
Isolation: [inline | branch | worktree]  (branch → /implement opens a feature branch + PR)
Notion: [task URL or "N/A — no task linked"]

Files to touch: [count]
  Modify: [list]
  Create: [list]

New interfaces:
  [list]

Test files:
  [list]

→ Run /clear, then /implement
   (or /implement .claude/briefs/<slug>.md for parallel agents)
```
