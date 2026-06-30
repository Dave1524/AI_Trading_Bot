# DOC-011 — Branch / PR / Worktree Workflow (agent-neutral)

The isolation policy for any brief-backed change, and the single source of truth both
`CLAUDE.md` (Claude Code) and `AGENTS.md` (Codex) — and any future coding agent — point
to. The **mechanics live in `scripts/`**, not in any one agent's prompt files, so every
agent runs the same code and the convention cannot drift.

## The three tiers

A change picks exactly one isolation tier. `/plan-feature` stamps it into the brief as
`**Isolation:** inline | branch | worktree`; `/implement` obeys it.

| Tier | When | Mechanism |
|---|---|---|
| **inline** | No brief — quick fix, docs/config, single file, no `src/` change | Stay on master, commit direct. This is the `/fix` path, not `/implement`. |
| **branch** *(default)* | Any brief-backed change, single session — the 90% case | `scripts/start_brief.sh <slug>` → feature branch in the main tree → PR |
| **worktree** | Genuine isolation: a concurrent agent/session on this same path, parallel agents, or master must stay runnable while you work | `scripts/new_worktree.sh <slug>` → `.worktrees/<slug>` with the four gotchas pre-handled |

Default = **branch**. A feature branch gives the PR, the tracking, and the safety at zero
extra cost. A worktree is the heavier tool; it earns its cost only when something else
needs the main tree to stay on master.

## Mechanics (call these, don't re-implement)

```bash
# branch tier (default)
scripts/start_brief.sh <slug>            # collision-safe; idempotent; refuses dirty tracked tree
make start-brief slug=<slug>             # same, via make

# inline tier (quick fix)
scripts/start_brief.sh <slug> --inline   # stay put; warns if on master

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

## Worktree gotchas (handled by `new_worktree.sh`, listed here so the why is durable)

All four stem from gitignored paths not materializing in a fresh worktree:

1. **Location** — use `.worktrees/<slug>` (gitignored), never `.claude/worktrees/` — the
   latter is scanned by the vitest default glob and runs stale duplicate tests.
2. **`.venv`** (gitignored) — a fresh worktree has none, so `Makefile`'s
   `PYTHON := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)` silently falls
   back to Homebrew `python3` → `No module named pytest`. The script symlinks it.
3. **`.claude/briefs/`** (gitignored) — the brief you made the worktree for isn't checked
   out. The script copies `current.md` + `<slug>.md` in.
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
