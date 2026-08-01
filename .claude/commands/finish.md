---
description: Verify, doc updates, archive brief, commit and push (PolyScalper AI)
---

You are executing the **/finish** workflow for **PolyScalper AI** (this repo).
Align with `CLAUDE.md` and the brief contract written by `/plan-feature`.

> Universal coding standards (SOLID, TDD, communication, git hygiene) live in the
> user-scope jbuitenhuis `shared` plugin (`standards.md`, auto-injected at
> SessionStart). This file holds **project-specific** workflow only.

`/finish` runs **after** `/implement` and **before** merging the feature branch to
`main` / `develop`.

## Brief path

The user invoked this as: `/finish $ARGUMENTS`

- If `$ARGUMENTS` includes a path ending in `.md`, use that as the brief.
- Otherwise use `.claude/briefs/current.md`.

If the brief file is missing, **stop** and say:

> *No brief found — run `/plan-feature` and `/implement` first.*

Use the named-brief form when multiple Claude instances are working in parallel. The
named brief is archived after docs are updated; `current.md` is NOT touched when a
named brief path is given.

## 1. Verification (brief contract + four gates — all must pass)

### 1a. Brief test-file contract (TDD enforcement)

Re-open the brief and read its **Files to create** section. Extract every path
whose filename contains `test` or `spec` (e.g. `tests/unit/test_hl_risk_agent.py`,
`tests/integration/test_executor_fusion.py`). These are the test files the brief
promised under Iron Law #2. For each extracted path, verify it exists:

```bash
# Replace the file list with the paths you extracted from the brief
for f in <path1> <path2> <path3>; do
  [ -f "$f" ] || { echo "MISSING TEST FILE: $f"; exit 1; }
done
```

If **any** promised test file is missing, **stop**:

> *TDD violation — brief promised test files were not created: [list].*
> *Iron Law #2 says code written before its test must be deleted and re-done test-first.*
> *Go back, write the missing tests, watch them fail, then implement. Do not /finish.*

**Edge cases:**
- If the brief's **Files to create** lists no test files at all but DOES list new
  source files in `src/`, this is a red flag. Pause and ask the user to confirm
  before proceeding — the brief may have skipped TDD planning.
- Pure docs-only, config-only, or migration-only briefs (no new `src/` code) are
  exempt from this check. Note in the completion checklist that the check was
  skipped and why.

### 1b. Four mechanical gates

From the repo root, run **all** of these and require fresh exit-0 output:

```bash
# Pick the right test target based on the brief's track:
#   HL brief  → make test-hl   (only tests/unit/test_hl_*.py; ~seconds)
#   Polymarket → make test     (unit + integration, parallel, no slow e2e)
make test         # or: make test-hl

# Lint clean
make lint

# Python type check (only if the repo has a configured type checker — check pyproject.toml /
# mypy.ini / pyrightconfig.json. If none configured, skip and note it in the checklist.)
# .venv/bin/python -m mypy src/   # uncomment when mypy is wired up
# .venv/bin/python -m pyright src/  # uncomment when pyright is wired up

# Frontend TS type check (Snag #39) — run ONLY if this brief touched a frontend file
# (*.ts / *.tsx / package.json / tsconfig*). `tsc -b` type-checks the dashboard AND its
# .test.ts files that vitest skips, so it catches errors that would otherwise only fail
# Docker's dashboard-build. Skip (and note it) for Python-only briefs — it needs
# node_modules, which node-less worktrees don't have. Diff from the merge-base against the
# WORKING TREE so it detects changes that aren't committed yet (this gate runs pre-commit).
BASE="$(git merge-base master HEAD)"
if git diff --name-only "$BASE" | grep -qE '\.tsx?$|(^|/)package\.json$|(^|/)tsconfig'; then
  make typecheck
fi

# Optional preflight (env + deps sanity)
make preflight
```

If any required step fails, **stop**:

> *Tests or checks failing — fix before /finish. Do not commit broken work.*

The four gates exist to catch regressions introduced by this brief. Do not bypass —
the days of "lint is broken anyway, ignore it" are over.

### 1c. SOLID architecture audit (production-grade gate)

If the brief includes a **SOLID mapping** section, verify that the implementation
honors it. If the brief pre-dates the SOLID template (no SOLID mapping section),
perform a lightweight check on any new `src/` modules.

**Automated checks:**

```bash
# 1. No SDK imports outside the adapter layer.
#    Adjust globs to match the SDKs the brief actually touches.

# CLOB SDK only in src/venues/polymarket/
rg "from py_clob_client|import py_clob_client" src/ \
   --glob '!**/venues/**' --glob '!**/__pycache__/**' -l

# Hyperliquid SDK only in src/venues/hyperliquid/
rg "from hyperliquid|import hyperliquid" src/ \
   --glob '!**/venues/**' --glob '!**/__pycache__/**' -l

# OpenAI/OpenRouter only in src/llm/adapters/
rg "from openai|from openrouter" src/ \
   --glob '!**/llm/adapters/**' --glob '!**/__pycache__/**' -l

# Raw redis only in src/redis_layer/
rg "^import redis$|^from redis " src/ \
   --glob '!**/redis_layer/**' --glob '!**/__pycache__/**' -l

# 2. No type/venue switches in agents
rg "venue == ['\"](polymarket|hyperliquid|hl)['\"]|isinstance\([^,]+, *HL[A-Z]" src/agents/ -l
```

If any produces hits in agents or transport files → **stop and fix**.

**Manual checks** (read the diff — project-specific layout rules):

1. **Domain purity** — `src/domain/` stays free of I/O and SDK imports (only types
   and `Protocol`s).
2. **Track separation** — no Polymarket `contracts/` types in HL code; no HL
   types leaking into Polymarket agents (see CLAUDE.md "Track Boundary Rules").
3. **OCP fit** — could a second venue / strategy / provider be added with only a
   new adapter + one factory registration? If not, the interface boundary is
   leaking — flag in the completion checklist.

If any check fails:

> *SOLID violation detected — [describe]. Fix before /finish. Production-grade means no AI slop.*

## 2. Update `memory/interfaces.md` (if the brief added public interfaces)

If the brief introduced any new agent, adapter, library export, Redis stream/key
contract, or REST/WS endpoint listed under **New interfaces**, append a dated entry
to the in-repo `memory/interfaces.md` using this format:

```
## <Module> (`src/path/to/file.py`)
- `function_name(arg: Type)` → `ReturnType` [YYYY-MM-DD]
- `ClassName(constructor_args)` [YYYY-MM-DD]
  - `method_name(args) → ReturnType`
- Redis: `hl:stream:<symbol>:<type>` — domain event payload [YYYY-MM-DD]
- Endpoint: `GET /api/path → ResponseType` [YYYY-MM-DD]
```

The registry is **append-only** — never rewrite history. Use today's ISO date.

After writing the in-repo file, sync to auto-memory with one Bash command:

```bash
mkdir -p /Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory
cp memory/interfaces.md /Users/davehamelink/.claude/projects/-Users-davehamelink-dev-AI-Trading-Bot/memory/interfaces.md
```

If the brief's **New interfaces** section is `None`, skip this step.

## 3. Documentation updates

Read the brief's **Documentation updates** section.

### 3a. DOC-004 (Development Plan)

Append a session entry to `Docs/DOC-004-Development_Plan.md` under the implementation
log:

```
### [YYYY-MM-DD] — [Feature name]
- Spec: [SPEC-XXX or N/A]
- Track: [Polymarket | HL]
- Files modified: [list]
- Files created: [list]
- New interfaces: [list]
- Tests added: [list]
```

### 3b. DOC-009 (Lessons Learned)

Append to `Docs/DOC-009-Lessons_Learned.md` only if there are **genuine** new
learnings (a gotcha about fakeredis, an SDK quirk, an unexpected schema constraint).
Otherwise:

```
### [YYYY-MM-DD] — [Feature name]
No new lessons — implementation matched brief.
```

Do not pad with filler. "We learned that TDD works" is filler.

### 3c. Other doc files named in the brief

If the brief's **Documentation updates** section names additional files
(e.g. `Docs/HL-Architecture.md`, `Docs/Unified-Agents-Roadmap.md`), update them
exactly as the brief specifies. Do not invent large new doc systems.

## 3.5. Snag list review (DOC-010)

Review the brief and the work just shipped against `Docs/DOC-010-Snag_List.md`
(canonical tracker, in-repo).

- If this brief **resolved** any `SNAG-NNN` item, mark it RESOLVED in
  `DOC-010-Snag_List.md` with today's date and the commit/PR reference. Use the
  `~~SNAG-NNN: title~~ RESOLVED` strikethrough + note pattern already in the file.
- If the work **surfaced** new tech debt intentionally left out of scope for this
  slice, append a new `SNAG-NNN` entry under **Next** (first-available-sprint
  candidates) or **Later** (backlog). Use the existing entry format: Source / Risk
  / Proposal / Affected.
- If neither applies, skip — do **not** invent snags to fill space.

Stage the updated `DOC-010-Snag_List.md` with the rest of the commit in step 5.

## 4. Archive the brief

Detect the track from the brief filename or `# Brief:` heading.

- **HL brief** (slug starts with `hl-`):
  ```bash
  mv <brief-path> .claude/briefs/Hyperliquid/briefs/Archive/YYYY-MM-DD-<kebab-feature-name>.md
  ```
- **Polymarket brief** (all others):
  ```bash
  mv <brief-path> .claude/briefs/Polymarket/archive/YYYY-MM-DD-<kebab-feature-name>.md
  ```

- **Named brief mode** (`/finish .claude/briefs/foo.md`): move that file. Do **not**
  touch `current.md`.
- **Default mode** (no path): move `.claude/briefs/current.md`.

Use **today's date** and derive `<kebab-feature-name>` from the brief's `# Brief:` title.
Always use `mv`, never Read+Write — the source file must not remain after archiving.

## 5. Commit and push

Stage **only** paths relevant to this feature: the files the brief lists (modify +
create), the doc updates from step 3, the snag list update from step 3.5, the
`memory/interfaces.md` append from step 2, and the archived brief destination.

**Avoid `git add -A` / `git add .`** so secrets, unrelated changes, and stray files
stay out of the commit.

Commit message — Conventional Commits + co-author:

```
feat: [short feature title from brief]

[One or two sentences on what shipped]

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
```

### 5a. Push the branch and open a PR (branch / worktree tiers)

First confirm where you are — collision safety per the multi-session rule:

```bash
git branch --show-current
```

**If on a feature branch** (the default `branch`/`worktree` tiers — anything not
`master`/`main`): push it and open a PR, then **stop**. `/finish` does **not** merge and
does **not** deploy — you review the PR diff and merge it yourself, then run `/deploy`
post-merge. (Rationale: live trading code is never pushed straight from a branch — see
`Docs/DOC-011-Branch-PR-Worktree-Workflow.md`.)

```bash
git push -u origin HEAD

gh pr create \
  --title "feat: [short feature title from brief]" \
  --body  "$(cat <<'EOF'
[One or two sentences on what shipped — from the brief.]

## Acceptance criteria
[The brief's AC, with PASS/PARTIAL/FAIL per the verification above.]

## Verification
- make test-hl (or make test): [N] passed
- make lint: clean
- SOLID audit: [one line]

[Paste the Product Owner Summary from step 7 here.]
EOF
)"
```

Capture the printed PR URL for the completion checklist. If a PR already exists for this
branch, `gh pr create` errors — that's fine; `gh pr view --json url -q .url` gets the URL.

**If on `master`/`main`:** stop. There is no direct-push path any more — `master` is protected
(PR required, four green CI checks, `enforce_admins` on), so `git push origin master` is rejected
for everyone including the owner. The `inline` tier was retired 2026-08-01. Move the commits onto
a branch and open a PR:

```bash
git switch -c <slug>
```

## 5.5. Close out Notion tracking (if the brief links a Notion task)

Notion is the product-owner-facing tracker; `/finish` keeps it in sync so a shipped
feature is never left showing "Planned". This step runs **only after** the commit +
push in step 5 succeed — never mark Notion Done for work that isn't committed.

**Find the Notion target.** Scan the brief body for a Notion link or id — an
`app.notion.com` / `notion.so` URL, or an explicit `**Notion:**` field that
`/plan-feature` may have stamped. If **none is present, skip this step** and note
"no Notion task linked" in the completion checklist. Do not guess or search the
workspace for a matching title — only act on a link the brief actually carries.

**Confirm before flipping (one line).** Notion is outward-facing state, so surface
the target first: print the page title + current Status and the ids you intend to
close. Proceed on the user's existing `/finish` go-ahead — they invoked the workflow
knowing it closes tracking — but if the page Status is already `Done`, skip silently.

**Mark Done.** Use the Notion MCP tools (`notion-fetch` to read schema + current
state, `notion-update-page` with `command: update_properties`,
`{"Status": "Done"}` — the Task Inbox status option is literally `Done`):

1. Fetch the linked page. Verify it really is this feature (title matches the brief),
   not a stale/wrong id — if it doesn't match, **stop and ask** rather than closing
   the wrong task.
2. Set the page Status → `Done`.
3. **Sub-items:** if the page is a parent `Feature` with a `Sub-item` relation AND
   this brief shipped the whole feature (not one story of many), fetch each sub-item
   and set any not-already-`Done` story to `Done`. If the brief is a single story
   under a larger feature, close only that story — leave the parent for its own
   `/finish`. When unsure whether the brief covers the full feature, close only the
   linked page and list the open sub-items in the checklist for the user to decide.
4. Re-fetch and confirm the Status actually changed (the update tool returns only an
   id; verify rather than assume).

If a Notion tool errors or the connector is unavailable (e.g. a headless run), do
**not** fail `/finish` — note "Notion update failed: <reason>" in the checklist and
continue. The commit is the source of truth; Notion is a mirror.

## 5.6. Deploy is a separate, post-merge step — `/finish` does NOT deploy

The branch → PR → **merge** → deploy flow keeps live trading code from ever being pushed
straight from a feature branch. `/finish` stops at "PR opened". Deploy happens later,
after you review and merge the PR, via the dedicated **`/deploy`** command
(`.claude/commands/deploy.md`), which pulls `origin/master` on the VPS, restarts the
affected systemd service, and verifies health — asking first.

So here, just **point the way**:

- **Branch/worktree tier (PR opened):** note in the checklist
  "PR opened → <url>; not live — merge the PR, then run `/deploy`." Do not SSH the VPS.
- **Inline tier (pushed to master) that is a live HL code path:** the change is already on
  master, so deploying is appropriate now — tell the user to run **`/deploy`** (it will
  ask before touching the box). `/finish` itself still does not SSH.
- **Not deployable** (Polymarket track, or research/backtest/docs/config-only whose brief
  `## Ops` says "no live deploy"): note "not deployable — <reason>" and skip.

After a worktree-tier merge, also remember the cleanup + re-validation (gotcha 4):
`git worktree remove .worktrees/<slug> && git branch -d <slug>`, then `make test-unit` on
master (the worktree tested against an empty `data/hl_trading.db`).

## 6. Completion checklist (print)

```
/finish complete — [title from # Brief: line]

✓ Brief test-file contract honored — [N] test files verified present
✓ make test (or test-hl) green
✓ make lint green
✓ Type check (skipped — none configured / mypy / pyright)
✓ make preflight green (or skipped if not relevant)
✓ SOLID architecture audit — no SDK leaks, dependency arrows inward, SRP holds
✓ memory/interfaces.md updated (or skipped if no new interfaces)
✓ DOC-004 updated
✓ DOC-009 updated (or "no new lessons" entry written)
✓ DOC-010 updated (or skipped if no snags resolved/surfaced)
✓ Brief archived → .claude/briefs/<track>/archive/YYYY-MM-DD-<name>.md
✓ Committed and pushed → [branch name]
✓ PR opened → [PR url]  ("deploy via /deploy once merged")
✓ Notion task closed → [page title] Done ([N] sub-items closed) (or skipped — no Notion task linked / update failed: <reason>)
✓ Deploy → NOT done by /finish — merge the PR, then run /deploy (or skipped — not deployable: <reason>)

Next: review + merge the PR → master, run /deploy if it's a live HL path, then start the
next brief with /plan-feature.
```

## 7. Product Owner summary (print)

After the completion checklist, print a plain-English summary for the product
owner. No code paths, no test counts, no implementation jargon — this is the
"what does this mean for the product" view. Every `/finish` run ends with this
block; the user should never have to ask for it manually.

If a section has nothing genuine to report, write `None.` under that heading —
do **not** pad with filler. Quality over length.

```
## Product Owner Summary — [feature title from brief]

**What shipped (plain English):**
[2–4 sentences describing the user- or product-facing change, framed from the
trader / product perspective, not the developer perspective. If the change is
internal infrastructure, say why it mattered to ship now.]

**Deferred (known, intentional):**
- [Scope the brief explicitly marked out-of-scope]
- [Snags created or updated during this session — reference SNAG-NNN ids]
- [Follow-up briefs expected but not yet scheduled]

**Risks & unknowns:**
- [Edge cases not covered by tests — real-world behavior that will only be
  validated in paper / staging / mainnet]
- [Dependencies on external systems: rate limits, exchange uptime, data-volume
  assumptions]
- [Spec ambiguities flagged during implementation and how they were resolved]

**Issues encountered (transparency, not blame):**
- [Test failures that had to be worked around and why]
- [Root-cause surprises — what you thought was wrong vs. what actually was]
- [Anything the product owner should know about how this came together]

**Recommended next action:**
[One line: merge after review / open follow-up brief for X / wait on external
dependency Y / schedule paper smoke test / promote testnet to mainnet / etc.]
```

## 8. Handoff baton (non-blocking)

After the Product Owner Summary, invoke the **`pm-handoff` skill**
(`.claude/skills/pm-handoff/SKILL.md`). It turns the one-line "Recommended next action" above into a
durable baton: it records this ship in `.claude/state/roadmap.md`, re-ranks the remaining work
(build-logic → keystone → Notion priority), and prints a paste-ready `/ship <next>` prompt.

**Advisory and non-blocking:** it never starts the next build — it stops at a recommendation you pick up
(usually in a fresh session). If the skill errors or the Notion connector is offline, note it and finish
anyway; the commit is already the source of truth.
