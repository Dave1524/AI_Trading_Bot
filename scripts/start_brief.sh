#!/usr/bin/env bash
# Branch setup for a brief-backed implement run — AGENT-NEUTRAL.
#
# Single source of truth for the git branch mechanics used by Claude's /implement,
# Codex (AGENTS.md), and any other coding agent. Keep the mechanics here, not in the
# prompt markdown, so every agent calls the same code and conventions cannot drift.
#
# Usage:
#   scripts/start_brief.sh <slug>            # branch tier (default): create/switch to <slug>
#
# The inline tier was RETIRED 2026-08-01. It stayed on master and committed direct, which
# `master` branch protection now rejects for everyone, owner included (4 required checks +
# PR required + enforce_admins). `--inline` is kept as a hard error rather than an unknown
# flag so an agent or script still passing it gets told why, instead of failing later at
# the push with a bare remote rejection.
#
# Idempotent: re-running on the same branch is a no-op. Refuses to branch from a dirty
# TRACKED tree or while sitting on an unrelated feature branch (multi-session collision
# guard — see Docs/DOC-011-Branch-PR-Worktree-Workflow.md).
#
# Exit codes: 0 ok · 2 usage · 3 unrelated-branch collision · 4 dirty tracked tree
#             5 retired inline tier
set -euo pipefail

slug="${1:-}"
mode="${2:-branch}"

if [[ -z "$slug" ]]; then
  echo "usage: start_brief.sh <slug>" >&2
  exit 2
fi

cd "$(git rev-parse --show-toplevel)"

# Collision safety: read HEAD now. Never trust a branch reading from an earlier step
# when another agent/session may share this working tree.
current="$(git branch --show-current)"

if [[ "$mode" == "--inline" || "$mode" == "inline" ]]; then
  echo "start_brief: REFUSING — the inline tier was retired 2026-08-01." >&2
  echo "  It committed straight to master, which branch protection now rejects for" >&2
  echo "  everyone (4 required checks + PR required + enforce_admins). A one-line fix" >&2
  echo "  is a one-line PR." >&2
  echo "  Use: scripts/start_brief.sh $slug     # branch tier" >&2
  exit 5
fi

# --- branch tier ---
if [[ "$current" == "$slug" ]]; then
  echo "start_brief: already on '$slug' — no-op."
  exit 0
fi

if [[ "$current" != "master" && "$current" != "main" ]]; then
  echo "start_brief: REFUSING — on unrelated feature branch '$current', not master/main." >&2
  echo "  Another task or agent may own this tree. Re-check 'git branch --show-current'," >&2
  echo "  finish/abandon that branch first, or isolate with scripts/new_worktree.sh <slug>." >&2
  exit 3
fi

# Refuse a dirty TRACKED tree. Untracked/ignored files are harmless — they carry to the
# new branch untouched and agents stage by name — so do NOT block on them.
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "start_brief: REFUSING — tracked changes present on '$current'. Commit or stash first." >&2
  git status --short >&2
  exit 4
fi

if git show-ref --verify --quiet "refs/heads/$slug"; then
  git switch "$slug"
  echo "start_brief: switched to existing branch '$slug'."
else
  git switch -c "$slug"
  echo "start_brief: created and switched to '$slug' (from '$current')."
fi
