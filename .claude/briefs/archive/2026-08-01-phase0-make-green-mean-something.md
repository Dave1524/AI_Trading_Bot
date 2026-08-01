# Brief: Phase 0 — Make green mean something

**Date:** 2026-08-01
**Isolation:** branch  (`scripts/start_brief.sh phase0-make-green-mean-something`)
**Verify:** `make test-e2e && make test && make test-hl`
**Extra-gates:** `make lint` and `make typecheck` (this brief adds a typecheck CI job — prove it runs locally first)

## Why this exists

`Docs/audits/spec-implementation-audit.md` (2026-08-01) found that `tests/e2e/` is collected by
**no** gate — not `make test`, not `make test-hl`, not `make test-slow` — and is **red** (6 failures).
`master` is **unprotected** (`gh api …/branches/master/protection` → 404), so CI is advisory and a red
build does not block a merge. `.claude/briefs/` is gitignored, so no requirement in this project is
reviewable in a PR *or* readable by an agent working in a fresh clone/worktree.

The goal of the phase: **make a green checkmark load-bearing**, so "I only merge PRs" becomes a safe
operating model. Nothing here changes trading behaviour.

## Acceptance criteria

1. **`tests/e2e/` is green.** `make test-e2e` exits 0 with 0 failures. The 9 `strict=True` xfails stay
   xfail (they are deliberate known-bug registrations, not failures) — do **not** delete or relax them.
2. **No test passes vacuously.** After the EV fix, `test_slippage_exceeds_one_percent_reject_100_percent`
   and `test_critical_path_latency_under_500ms` must reach the behaviour they claim to test — verified
   by asserting on the *reason* / by inspecting the emitted decision events, not just the outcome.
3. **CI collects e2e and typecheck.** `.github/workflows/ci.yml` has four jobs; a PR that breaks an
   e2e test or a TS type fails CI.
4. **The docs stop lying.** `CLAUDE.md` §Testing + §Verification describe what CI actually runs.
   (The current claim that `make test-all` is the CI target is false.)
5. **PR template exists** at `.github/pull_request_template.md` and forces the three closure states.
6. **`.claude/briefs/` is tracked in git**; a fresh `git clone` contains the briefs.
7. **Branch protection is documented and ready to apply** — the exact command is in the brief and in
   `Docs/DOC-011-…`; it is **NOT** executed by `/implement` (see "Operator step" below).
8. `make test`, `make test-hl`, `make lint` all still green. No production behaviour change: the only
   `src/` change permitted by this brief is **none**.

---

## Task 0.1 — Fix the 6 red e2e tests

### Root cause A — 5 tests in `tests/e2e/test_dashboard.py` (`assert 401 == 200`)

Diagnosed, not guessed. `src/dashboard_api/main.py:108` applies `_jwt = [Depends(jwt_required)]` to the
routes. Both `tests/unit/conftest.py:29` and `tests/integration/conftest.py:8` carry an **identical**
autouse `_bypass_jwt` fixture that overrides it. `tests/e2e/` has **no conftest.py at all** — the auth
change updated two of three test trees, and no gate ran the third.

**Do not add a third copy.** That is the duplication the repo's own rule ("One concept, every site —
collapse them to a single owner") forbids, and a third copy would drift the same way. Instead:

- Move the `_bypass_jwt` autouse fixture **up into the root `tests/conftest.py`** (which already exists
  and is already imported by the e2e tests: `from tests.conftest import redis_client, redis_ops,
  default_config`). One owner, applies to unit + integration + e2e.
- **Keep the carve-out** currently in the unit copy: skip the override for `test_dashboard_auth.py`,
  which tests the real JWT flow on its own FastAPI app instance. Keep the `try/except → yield` so the
  fixture is a no-op when `dashboard_api` cannot be imported.
- **Delete** `_bypass_jwt` from `tests/unit/conftest.py` and `tests/integration/conftest.py`.
  Leave `_pin_code_revision` in `tests/unit/conftest.py` untouched.

**Prove the move actually gates.** After it, temporarily comment out the fixture and confirm the five
`test_dashboard.py` tests go red again. A fixture that passes whether or not it exists pins nothing.

### Root cause B — `test_full_pipeline.py::test_executor_writes_trade_log_paper_mode`

`_seed_pipeline(…, ev_bps=10.0)` seeds a signal with `ev_after_costs_bps=10.0`, but
`config/defaults.yaml:201` sets `min_edge_buffer_bps: 200.0` ("require ~2% edge after costs before
trading"). The buffer was raised, the fixture never was. Log confirms:
`event=signal_rejected reason=ev_below_buffer ev_after_costs_bps=10.0 buffer=200.0`.

**The test is stale; production is correct.** Do **not** lower the buffer, and do **not** touch
`src/executor/` or `config/defaults.yaml` — this is PARKED Polymarket code.

Fix so it cannot drift again: derive the seeded EV from the config instead of hardcoding it, e.g.
`_seed_pipeline` takes the configured `min_edge_buffer_bps` and seeds comfortably above it for the
"should trade" case. A future buffer change then moves the fixture with it.

### The part that matters more than the failing test

`_seed_pipeline(…, ev_bps=10.0)` is used by **three** tests (lines 66, 81, 97). Two of them are
**green today** — and green for the wrong reason: every signal is rejected at the EV gate before the
behaviour under test is exercised.

- `test_slippage_exceeds_one_percent_reject_100_percent` asserts a reject. It would pass with the
  slippage logic deleted.
- `test_critical_path_latency_under_500ms` measures a cycle that bails early.

Both must be raised above the buffer too, and then made to assert on the **reason**, so the
slippage test fails if the rejection comes from `ev_below_buffer` rather than slippage. If raising the
EV makes either of them genuinely fail, **stop and report** — that is a real defect, not a fixture bug,
and it is out of this brief's scope to fix.

---

## Task 0.2 — CI collects everything that gates

**Makefile** — add a target (e2e runs serial in ~3.4s; the docker and canary tests self-skip when the
infrastructure is absent, so no marker filter is needed):

```make
# E2E suite — collected by CI. Docker/canary tests self-skip without infra.
test-e2e:
	TZ=UTC $(PYTHON) -m pytest tests/e2e/ -q
```

Add `test-e2e` to the `.PHONY` line.

**`.github/workflows/ci.yml`** — two new jobs alongside `lint` and `test`:

- `e2e` — `needs: lint`, same Python 3.10 + `requirements-dev.txt` setup as the `test` job, runs
  `make test-e2e`.
- `typecheck` — `actions/setup-node` (`cache: npm`, `cache-dependency-path: package-lock.json`),
  `npm ci`, then `make typecheck`. Closes Snag #39 at CI level. Independent of `lint` — no `needs`.

Note the **job `name:` strings** you choose — they are what branch protection must list as required
checks in Task 0.3. Keep them short and stable: suggest `lint`, `test`, `e2e`, `typecheck` as job IDs
with human names `Lint (ruff)`, `Tests (unit + integration)`, `E2E`, `Typecheck (tsc)`.

**`CLAUDE.md`** — update to match reality:
- §Testing: document `make test-e2e`, and correct the statement about what CI runs.
- §Verification: `pre-merge: make test-slow` is now wrong-shaped — e2e is a CI gate, not a manual
  pre-merge ritual. Fold `make test-e2e` into the gate list and say plainly which four checks CI runs.

---

## Task 0.3 — Branch protection  *(OPERATOR STEP — do not execute)*

This changes repository settings on GitHub. `/implement` must **not** run it. Write the command into
`Docs/DOC-011-Branch-PR-Worktree-Workflow.md` under a new "Branch protection" heading, print it in the
`/finish` summary, and leave it for Dave to run **after** the PR merges (the required checks must
already exist on `master` or every subsequent PR blocks).

```bash
gh api -X PUT repos/:owner/:repo/branches/master/protection --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": ["Lint (ruff)", "Tests (unit + integration)", "E2E", "Typecheck (tsc)"]
  },
  "enforce_admins": false,
  "required_pull_request_reviews": null,
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
```

`enforce_admins: false` is deliberate — Dave is the only maintainer and needs an escape hatch.
`required_pull_request_reviews: null` because a solo repo cannot satisfy a review requirement;
the PR *is* the review surface. Verify afterwards with
`gh api repos/:owner/:repo/branches/master/protection` returning 200 rather than 404.

---

## Task 0.4 — PR template

`.github/pull_request_template.md`. It exists to make the morning read 30 seconds. Required sections:

- **Requirement** — spec/story/snag ID + link, and the brief path (now tracked, thanks to 0.5).
- **What changed** — one paragraph, behaviour not diff.
- **Evidence** — the gate commands run and their result. "Tests pass" is not evidence; paste the line.
- **Closure** — a checklist forcing every requirement in the brief into exactly one of three states:
  implemented + verified / explicitly dropped (with the reason) / deferred (with a link to where it is
  now tracked). Include the explicit line: *there is no fourth state.*
- **Deferred items** — table: item, why, where tracked. Empty is a valid answer; blank is not.
- **Risk** — trading-behaviour change yes/no; if yes, what could go wrong live.

---

## Task 0.5 — Un-gitignore `.claude/briefs/`

Remove lines 68-69 of `.gitignore` (`# Claude briefs (session tooling)` / `.claude/briefs/`).

304 markdown files, 3.4 MB, all text. Secret-scanned clean (no API-key / private-key / password
patterns). `.DS_Store` is already covered by `.gitignore:29`; confirm the three `.DS_Store` files under
`.claude/briefs/` are not staged.

Commit them as their own commit (`chore(briefs): track briefs in git so PRs and agents can read them`)
so the substantive diff in this PR stays reviewable.

Add a short note to `Docs/DOC-011-Branch-PR-Worktree-Workflow.md`: briefs are now tracked, so the
"copy the briefs into a fresh worktree" gotcha no longer applies to newly-committed briefs.
Do **not** modify `scripts/new_worktree.sh` in this brief — a copy of a now-tracked file is harmless,
and changing the script is a separate, testable change.

---

## Files to modify

- `tests/conftest.py` — receives the single-owner `_bypass_jwt` autouse fixture (with the
  `test_dashboard_auth` carve-out and the `try/except → yield` guard).
- `tests/unit/conftest.py` — delete `_bypass_jwt`; keep `_pin_code_revision` and `PINNED_CODE_REVISION`.
- `tests/integration/conftest.py` — delete `_bypass_jwt` (file may become fixture-free; keep the file).
- `tests/e2e/test_full_pipeline.py` — `_seed_pipeline` derives EV from the configured buffer; all three
  call sites raised above it; slippage test asserts the rejection **reason**.
- `Makefile` — add `test-e2e` target + `.PHONY` entry.
- `.github/workflows/ci.yml` — add `e2e` and `typecheck` jobs.
- `.gitignore` — remove the `.claude/briefs/` entry (lines 68-69).
- `CLAUDE.md` — §Testing and §Verification (gate contract) updated to describe the real CI.
- `Docs/DOC-011-Branch-PR-Worktree-Workflow.md` — new "Branch protection" section with the `gh api`
  command; note that briefs are now tracked.

## Files to create

- `.github/pull_request_template.md` — see Task 0.4.
- (git only) `.claude/briefs/**` — 304 existing markdown files become tracked.

**Explicitly not created:** `tests/e2e/conftest.py`. A third copy of the JWT fixture is the wrong fix.

## Test plan

- `make test-e2e` — 0 failed, 9 xfailed, 7 skipped (docker + canary self-skip locally). This is the
  new gate; before this brief the suite was `6 failed, 33 passed`.
- **Mutation check on the fixture move** — comment out `_bypass_jwt` in `tests/conftest.py`; the five
  `test_dashboard.py` tests must go red. Restore. (A fixture whose absence changes nothing is not a fix.)
- **Mutation check on the EV fix** — with EV raised, revert `src/executor/slippage` behaviour mentally
  by confirming the slippage test's asserted reason is `slippage`-derived and not `ev_below_buffer`.
  If the test cannot distinguish those two, it is not yet testing slippage.
- `make test` and `make test-hl` — unchanged, green. Confirms moving the fixture to the root conftest
  did not alter unit/integration behaviour.
- `make lint` — green.
- `make typecheck` — green locally (requires `node_modules`; `npm ci` if missing). Proves the new CI
  job will pass rather than shipping a job that fails on first run.
- CI itself: after `/finish` opens the PR, all four jobs must be green **on the PR** before Dave
  applies branch protection. Check `gh pr checks` — do not trust the local run alone.

## Out of scope / do not touch

- **Any file under `src/`.** This brief changes tests, CI, docs and gitignore only. If a genuine
  production defect surfaces (see the EV note above), stop and report it — do not fix it here.
- The 9 `strict=True` xfails in `tests/e2e/test_scenario_*.py`. They are the audit's *good* pattern:
  deferred work registered as executable intent. Leave them.
- `config/defaults.yaml` — `min_edge_buffer_bps: 200.0` is correct.
- The P0 live/research stop-floor divergence (audit finding F-01, `HLRiskAgent._stop_config_for_signal`).
  That is Phase 2, a separate brief, and it touches trading behaviour.
- `scripts/new_worktree.sh` — see Task 0.5.
- Spec Kit initialisation. Separate decision, separate brief.
- The 14 unmerged branches / un-pushed Phase C work. That is Phase 1, and it is Dave's call per branch.

## Notes / preconditions

- Confirmed on `master` @ `3e9177d`, working tree clean except untracked `Docs/audits/` (the audit
  report from the previous session). **Commit `Docs/audits/spec-implementation-audit.md` first** —
  it is the justification for this whole brief and currently exists only on this machine.
- Measured baselines, not assumed: `pytest tests/e2e/ -q` → `6 failed, 33 passed, 7 skipped,
  9 xfailed in 3.43s`. Full e2e is **3.4 seconds**, so adding it to CI costs essentially nothing.
- `gh api repos/:owner/:repo/branches/master/protection` → 404 "Branch not protected". Verified today.
- `package-lock.json` exists (176 KB), so `npm ci` is valid in CI.
- `pyproject.toml` has no `pytest-timeout`; do not pass `--timeout` to pytest.
- Ordering constraint: **CI jobs must be merged to `master` before branch protection is applied.**
  Protection referencing a check that has never run on `master` blocks every subsequent PR.
- This is Polymarket (PARKED) test code being repaired. It stays green per CLAUDE.md's parked-track
  rule; it is not new Polymarket work.
