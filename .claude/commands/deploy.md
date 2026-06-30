---
description: Deploy a merged change to the live HL VPS — post-merge only (PolyScalper AI)
---

You are executing the **/deploy** workflow for **PolyScalper AI** (this repo).

`/deploy` runs **after** a PR has been merged to `master` — it is the post-merge half of
the branch → PR → merge → deploy flow (see `Docs/DOC-011-Branch-PR-Worktree-Workflow.md`).
`/finish` deliberately stops at "PR opened" and does **not** deploy, so live trading code
is never pushed straight from a feature branch. This command is where deploy lives now.

Deployment is hard-to-reverse, outward-facing, and changes live trading risk. **Never
deploy without an explicit go-ahead**, and never act on an un-merged branch.

## 0. Pre-flight — confirm the change is actually on master

```bash
git fetch origin master
git log --oneline -3 origin/master
```

Confirm the commit you intend to deploy is present on `origin/master` (i.e. the PR was
merged). If it is **not** on master — still an open PR — **stop**:

> *Not deployable yet — <commit/PR> is not on origin/master. Merge the PR first, then /deploy.*

## 1. Decide if this is even deployable

Skip and say why when the change is:
- **Polymarket track** — not on the VPS.
- **Research / backtest / docs / config-only** whose brief `## Ops` section says
  "no live deploy" / "no restart" (e.g. a strategy stays paused). Honor the brief's Ops note.

## 2. Ask before deploying (mandatory)

Use `AskUserQuestion`:
- `question`: "This is merged to master but not live yet. Deploy to the VPS now?"
- `header`: "Deploy"
- options: `[{label: "Deploy now", description: "git pull + restart the affected service on 138.201.88.30, then verify health"}, {label: "Skip", description: "Leave the VPS on the old code; deploy manually later"}]`

Surface the **risk one-liner** alongside the question when the change alters live trading
behavior (new/looser risk gate, stop geometry, sizing, a strategy un-pause): state what
changes about live risk so the go-ahead is conscious.

**If "Skip":** note "VPS deploy skipped — still on <old commit>" and stop.

## 3. Deploy and verify

The live HL stack runs on the VPS (`root@138.201.88.30`, repo `/root/AI_Trading_Bot`,
venv `venv/`) as systemd host services: `hl-trading-bot` (engine) and `hl-dashboard-api`
(API + frontend). All steps are read-only-safe SSH; **never** `--steal-lock` against a
live engine.

```bash
# 1. Pull the merged commit
ssh root@138.201.88.30 'cd /root/AI_Trading_Bot && git pull --ff-only origin master'

# 2a. Engine change (risk / strategy / exits / sizing / pipeline / config dicts):
ssh root@138.201.88.30 'systemctl restart hl-trading-bot'
#    Restart rides a ~30s engine-lock TTL backoff — "activating" then "active" is normal.
#    Startup clock-skew / "data stale" warnings are the candle backfill replaying — transient.

# 2b. Dashboard backend route change → restart hl-dashboard-api ONLY (never the engine):
ssh root@138.201.88.30 'systemctl restart hl-dashboard-api'

# 2c. Frontend change → build dist locally, rsync, restart the API service:
#     npm --prefix frontend run build && rsync dist/ to the box, then restart hl-dashboard-api.
```

**Verify it actually came up (do not assume):**

```bash
# Running the new commit + service active
ssh root@138.201.88.30 'cd /root/AI_Trading_Bot && git log --oneline -1 && systemctl is-active hl-trading-bot'
# Engine health: data fresh + all agents heartbeating
ssh root@138.201.88.30 'redis-cli get system:data_stale && redis-cli --scan --pattern "system:health:hl_*"'
```

Confirm the running commit matches what was merged, the service is `active` (after the
lock-TTL settle), `system:data_stale` is `0`, and the HL agents are heartbeating. For a
dashboard deploy, hit the changed endpoint instead. If verification fails, say so plainly
with the output — do not claim a green deploy you did not observe.

## 4. Report

```
/deploy complete — [feature]
✓ origin/master @ [commit] pulled on VPS
✓ [hl-trading-bot | hl-dashboard-api] active, data_stale=0, agents heartbeating
```
