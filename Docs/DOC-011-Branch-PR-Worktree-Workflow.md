# DOC-011 — Branch / PR / Worktree Workflow (agent-neutral)

The isolation policy for any brief-backed change, and the single source of truth both
`CLAUDE.md` (Claude Code) and `AGENTS.md` (Codex) — and any future coding agent — point
to. The **mechanics live in `scripts/`**, not in any one agent's prompt files, so every
agent runs the same code and the convention cannot drift.

## The two tiers

A change picks exactly one isolation tier. `/plan-feature` stamps it into the brief as
`**Isolation:** branch | worktree`; `/implement` obeys it.

| Tier | When | Mechanism |
|---|---|---|
| **branch** *(default)* | Any change — the 90% case, and now the floor | `scripts/start_brief.sh <slug>` → feature branch in the main tree → PR |
| **worktree** | Genuine isolation: a concurrent agent/session on this same path, parallel agents, or master must stay runnable while you work | `scripts/new_worktree.sh <slug>` → `.worktrees/<slug>` with the four gotchas pre-handled |

Default = **branch**. A feature branch gives the PR, the tracking, and the safety at zero
extra cost. A worktree is the heavier tool; it earns its cost only when something else
needs the main tree to stay on master.

### The retired inline tier (2026-08-01)

There used to be a third tier — `inline`: stay on master and commit direct, for a quick
docs/config fix. **It is gone**, and `scripts/start_brief.sh <slug> --inline` now exits 5
with the reason rather than silently succeeding.

Branch protection on `master` (Snag #71) requires a PR and four green checks, and
`enforce_admins` is on, so a direct push is rejected for **everyone including the repo
owner**. The inline tier was a documented path that could no longer work. Keeping it would
have meant a warning at `start_brief` time and an opaque remote rejection minutes later at
the push.

Nothing of value is lost: a one-line fix is now a one-line PR. That is a few extra seconds,
and in exchange every change to master — including the ones that "obviously don't need it" —
carries a diff, a CI run and a record. Those exact changes are the ones the 2026-08-01 audit
found accumulating unreviewed.

## Mechanics (call these, don't re-implement)

```bash
# branch tier (default)
scripts/start_brief.sh <slug>            # collision-safe; idempotent; refuses dirty tracked tree
make start-brief slug=<slug>             # same, via make

# worktree tier (isolation)
scripts/new_worktree.sh <slug>           # .worktrees/<slug> + .venv symlink + brief copy + caveat
make new-worktree slug=<slug>            # same, via make
```

`start_brief.sh` reads `git branch --show-current` on entry (multi-session collision
guard), refuses to branch from a dirty **tracked** tree (untracked/ignored files are
harmless and carry over untouched), and refuses to branch off an unrelated feature branch.

## The PR flow

1. `/plan-feature <id>` — writes the brief, stamps `**Isolation:**` and the slug.
2. `/clear` → `/implement` — `start_brief.sh` puts you on `<slug>`; TDD; tests green.
3. `/finish` — verifies gates, updates docs, commits, **pushes the branch and opens a PR
   with `gh pr create`, then stops.** It does **not** deploy.
4. **You** review the PR diff and merge it to master.
5. `/deploy` (post-merge) — pulls master on the VPS, restarts the affected service,
   verifies health. Deploy is decoupled from `/finish` precisely so live trading code is
   never pushed straight from a feature branch.

## Branch protection (what makes step 4 safe)

Steps 1–5 only work as written if a green PR *means* something. Until 2026-08-01 `master` was
unprotected — `gh api repos/:owner/:repo/branches/master/protection` returned **404** — so CI was
advisory and a red build did not block a merge.

**Applied 2026-08-01.** Current state, verified via the API:

```
required checks: Lint (ruff) · Tests (unit + integration) · E2E · Typecheck (tsc)
strict: true            # branch must be up to date before merging
pr_required: true       # required approvals 0 — a solo repo cannot satisfy a review requirement
enforce_admins: true    # binds the owner too; this is what makes a red check actually block
force_push / deletions / linear / lock: false
```

`enforce_admins: true` is the deliberate part. Left off, the rule binds everyone *except* the
person doing the merging — which is the wrong side of the trade when that person is also the
only reviewer. **If CI itself breaks**, untick "Do not allow bypassing" in the branch-protection
UI, merge the fix, re-tick: a deliberate, visible act rather than a standing exemption.

To reapply from scratch (e.g. on a fork), run the command below **after** the four CI jobs have
run at least once — a required check that has never reported blocks every subsequent PR.

```bash
gh api -X PUT repos/:owner/:repo/branches/master/protection --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["Lint (ruff)", "Tests (unit + integration)", "E2E", "Typecheck (tsc)"]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 0,
    "dismiss_stale_reviews": false,
    "require_code_owner_reviews": false
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

- `contexts` must match the **job `name:` strings** in `.github/workflows/ci.yml` exactly.
  Rename a job and you silently drop its gate — the rename is not an error, the check just
  stops being required.
- `enforce_admins: true` — see above. This is the setting that decides whether the gate is
  real or decorative.
- `required_approving_review_count: 0` — a solo repo cannot satisfy a review requirement, but
  the enclosing object must still be present: it is what forces changes through a PR at all.
  Setting the whole object to `null` leaves direct pushes to master allowed.

Verify what actually applied, not what the settings page said:

```bash
gh api repos/:owner/:repo/branches/master/protection --jq \
  '{checks: .required_status_checks.contexts, strict: .required_status_checks.strict,
    pr_required: (.required_pull_request_reviews != null), admins: .enforce_admins.enabled}'
```

## Worktree gotchas (handled by `new_worktree.sh`, listed here so the why is durable)

All four stem from gitignored paths not materializing in a fresh worktree:

1. **Location** — use `.worktrees/<slug>` (gitignored), never `.claude/worktrees/` — the
   latter is scanned by the vitest default glob and runs stale duplicate tests.
2. **`.venv`** (gitignored) — a fresh worktree has none, so `Makefile`'s
   `PYTHON := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)` silently falls
   back to Homebrew `python3` → `No module named pytest`. The script symlinks it.
3. **`.claude/briefs/`** — **no longer gitignored since 2026-08-01.** A brief *is* the
   requirement, so it must be reviewable in the PR and readable by an agent in a fresh clone
   or worktree; untracked it was neither. Committed briefs now check out normally. The script
   still copies `current.md` + `<slug>.md` in, which covers the brief you just wrote and have
   not yet committed — a copy of an already-tracked file is harmless.
4. **`data/hl_trading.db`** (gitignored) — the worktree gets an **empty** DB, so
   DB-content-dependent tests pass falsely in-worktree. After merge, re-run
   `make test-unit` on master to trust them. (`make test-hl` is also only a `test_hl_*`
   subset — re-run `make test-unit` on the combined master after any worktree merge.)

## Concurrency rule

Two agents (Claude, Codex, or otherwise) on the **same** working directory share one git
HEAD and will clobber each other's branch switches and commits. So:

- **Sequential** multi-agent (one at a time) → branch tier is fine; entry collision guard
  in `start_brief.sh` catches a stale HEAD.
- **Concurrent** multi-agent → the **worktree tier is mandatory** for whichever agent is
  not on the main tree. Each agent gets its own `.worktrees/<slug>`. Never two on one path.

## Cleanup after merge

```bash
git worktree remove .worktrees/<slug>
git branch -d <slug>
make test-unit        # re-validate on the populated master DB (gotcha 4)
```
