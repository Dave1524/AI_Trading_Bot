#!/usr/bin/env bash
# Worktree bootstrap — AGENT-NEUTRAL.
#
# The ONE place the four repo-specific worktree gotchas are handled, so they are
# impossible to forget instead of remembered (see Docs/DOC-011-Branch-PR-Worktree-Workflow.md):
#   1. Location .worktrees/<slug>  — NOT .claude/worktrees (that path pollutes the vitest glob).
#   2. .venv symlink               — .venv is gitignored, so a fresh worktree falls back to
#                                     Homebrew python3 and `make test*` dies with "No module named pytest".
#   3. Brief copy                  — .claude/briefs is gitignored, so the brief you made the
#                                     worktree FOR is missing until copied in.
#   4. Empty data/hl_trading.db    — data/ is gitignored, so the worktree DB is empty; DB-content
#                                     tests pass FALSELY here. Re-run `make test-unit` on master after merge.
#
# Usage: scripts/new_worktree.sh <slug>
set -euo pipefail

slug="${1:-}"
if [[ -z "$slug" ]]; then
  echo "usage: new_worktree.sh <slug>" >&2
  exit 2
fi

root="$(git rev-parse --show-toplevel)"
cd "$root"

wt=".worktrees/$slug"

# 1. Create the worktree at the convention location (branches from the current HEAD —
#    run this from an up-to-date master so the worktree carries integrated work).
if [[ -e "$wt" ]]; then
  echo "new_worktree: '$wt' already exists — reusing." >&2
elif git show-ref --verify --quiet "refs/heads/$slug"; then
  git worktree add "$wt" "$slug"
else
  git worktree add "$wt" -b "$slug"
fi

# 2. .venv symlink (gitignored, invisible to the diff).
if [[ ! -e "$wt/.venv" && -d "$root/.venv" ]]; then
  ln -s "$root/.venv" "$wt/.venv"
  echo "new_worktree: symlinked .venv -> $root/.venv"
fi

# 3. Copy the gitignored briefs so /implement can find them.
if [[ -d "$root/.claude/briefs" ]]; then
  mkdir -p "$wt/.claude/briefs"
  cp "$root/.claude/briefs/current.md" "$wt/.claude/briefs/" 2>/dev/null || true
  if [[ -f "$root/.claude/briefs/$slug.md" ]]; then
    cp "$root/.claude/briefs/$slug.md" "$wt/.claude/briefs/"
  fi
  echo "new_worktree: copied briefs (current.md + $slug.md if present)"
fi

cat >&2 <<EOF

new_worktree: ready -> $wt
  Work there:  cd $wt
  CAVEAT (gotcha 4): data/hl_trading.db is EMPTY in this worktree. DB-content tests pass
    falsely here — after merge, re-run 'make test-unit' on MASTER to trust them.
  Cleanup after merge:  git worktree remove $wt && git branch -d $slug
EOF
