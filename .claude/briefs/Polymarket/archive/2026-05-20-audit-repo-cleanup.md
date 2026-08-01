# Brief: Audit — Repo cleanup (tracked artifacts, requirements, .gitignore)
**Spec:** N/A (audit issue #12)  **Date:** 2026-05-20

## Acceptance criteria
- Log data and superseded files removed from git tracking:
  - `paper_monitor.jsonl` (43KB log) — untracked + deleted from disk
  - `polyscalper-dashboard.jsx` (45KB superseded dashboard) — untracked + deleted from disk
  - `=0.10.0` and `=0.25.0` (botched pip-install artifacts) — untracked + deleted from disk
- `httpx` declared in exactly one requirements file (drop the duplicate; keep the highest pin compatible with both runtime and dev usage).
- `.gitignore` covers: `*.jsonl`, `.coverage`, `dump.rdb`, `dist_backup/`, `test_output/`.
- `make lint` clean.
- `make test-unit` passes (sanity check — no test should depend on these files).

## Confirmed current state (verified, 2026-05-20)
- `git ls-files | grep -E "(paper_monitor\.jsonl|polyscalper-dashboard\.jsx|^=)"` returns all four files → they are tracked.
- All four files exist on disk in repo root.
- `.gitignore` already lists: `.coverage`, `dump.rdb`, `dist_backup/`, `test_output/`, `=0.25.0`, `=0.10.0` — but the pip artifacts are still tracked from before they were ignored. **Git does not retroactively untrack ignored files; explicit `git rm --cached` is required.**
- `.gitignore` currently has `logs/*.jsonl` — narrower than required. Broaden to `*.jsonl` (replace, do not add — keep file flat).
- `requirements.txt` has `httpx>=0.25.0`; `requirements-dev.txt` has `httpx>=0.27.0`. Duplicate declaration; `requirements-dev.txt` typically inherits runtime deps via `-r requirements.txt`. Keep the higher pin (`>=0.27.0`) in `requirements.txt`; remove the line from `requirements-dev.txt`.

## Files to modify
- `.gitignore` — replace `logs/*.jsonl` with `*.jsonl` (so any stray `*.jsonl` anywhere in the tree is ignored). Existing entries for `.coverage`, `dump.rdb`, `dist_backup/`, `test_output/` are present — confirm and leave intact. Remove the no-longer-needed `=0.10.0` and `=0.25.0` lines once the files are deleted (since `*` glob can't help here, leave them only if you choose to keep the historical pattern; otherwise drop).
- `requirements.txt` — bump `httpx>=0.25.0` → `httpx>=0.27.0` (adopt the dev pin as canonical).
- `requirements-dev.txt` — remove the `httpx>=0.27.0` line entirely. If the dev file does not already include `-r requirements.txt`, verify httpx is still reachable; if not, leave a single declaration in `requirements-dev.txt` and remove from `requirements.txt` instead — exactly one declaration is required, do not double-declare.

## Files to delete (from git AND disk)
- `paper_monitor.jsonl`
- `polyscalper-dashboard.jsx`
- `=0.10.0`
- `=0.25.0`

Use `git rm <file>` for each (removes from index AND working tree). Do NOT use `git rm --cached` alone — these are not files anyone needs locally.

## Files to create
None.

## New interfaces
None — repo hygiene only.

## Test plan
- Run `make lint` — must pass.
- Run `make test-unit` — must pass (no test should reference the deleted files; if any does, the test was already broken).
- `git status` — clean working tree after commit; no untracked artifacts remaining.
- `git ls-files | grep -E "(paper_monitor\.jsonl|polyscalper-dashboard\.jsx|^=)"` — must return empty.
- `grep -c "^httpx" requirements*.txt | grep -v ":0"` — exactly one file should report a non-zero count.

## Do not touch
- `src/` — no source code changes.
- `Docs/` — no doc changes.
- Other entries in `.gitignore` — only the targeted lines.
- Any test files — none should reference these artifacts.

## Pre-conditions / notes
- This is a config/docs-only brief — exempt from full SOLID audit per the audit issue.
- The .gitignore entries for `=0.10.0`/`=0.25.0` were added previously but the files remained tracked. Deletion via `git rm` is the fix.
- After `git rm paper_monitor.jsonl`, future paper-monitor runs that recreate the file will be ignored by `*.jsonl`. If the runtime expects to keep `paper_monitor.jsonl` in repo root, confirm the path is now under `logs/` (already covered by the existing `logs/*.jsonl` pattern that we're widening).
- Single atomic commit — title: `chore: untrack log/superseded artifacts; dedupe httpx; broaden .gitignore`.
