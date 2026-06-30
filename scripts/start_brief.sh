#!/usr/bin/env bash
# Branch setup for a brief-backed implement run — AGENT-NEUTRAL.
#
# Single source of truth for the git branch mechanics used by Claude's /implement,
# Codex (AGENTS.md), and any other coding agent. Keep the mechanics here, not in the
# prompt markdown, so every agent calls the same code and conventions cannot drift.
#
# Usage:
#   scripts/start_brief.sh <slug>            # branch tier (default): create/switch to <slug>
#   scripts/start_brief.sh <slug> --inline   # inline tier: stay on current branch (quick fix)
#
# Idempotent: re-running on the same branch is a no-op. Refuses to branch from a dirty
# TRACKED tree or while sitting on an unrelated feature branch (multi-session collision
# guard — see Docs/DOC-011-Branch-PR-Worktree-Workflow.md).
#
# Exit codes: 0 ok · 2 usage · 3 unrelated-branch collision · 4 dirty tracked tree
set -euo pipefail

slug="${1:-}"
mode="${2:-branch}"

if [[ -z "$slug" ]]; then
  echo "usage: start_brief.sh <slug> [--inline]" >&2
  exit 2
fi

cd "$(git rev-parse --show-toplevel)"

# Collision safety: read HEAD now. Never trust a branch reading from an earlier step
# when another agent/session may share this working tree.
current="$(git branch --show-current)"

if [[ "$mode" == "--inline" || "$mode" == "inline" ]]; then
  echo "start_brief: inline mode — staying on '$current'."
  if [[ "$current" == "master" || "$current" == "main" ]]; then
    echo "start_brief: WARNING — commits will land directly on '$current' (no PR isolation)." >&2
  fi
  exit 0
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
