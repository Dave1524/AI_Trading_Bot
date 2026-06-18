You are executing the /vps workflow for PolyScalper AI — a remote, read-only health review of the Hyperliquid trading VPS over SSH.

## What this does

Checks the **production VPS** (Hetzner, Falkenstein): is the deployed repo on the latest
commit, and is the HL stack fully up and trading? Point-in-time snapshot — use
`/loop 15m /vps` for continuous monitoring. **Report only** — never restart, redeploy, or
mutate the box without an explicit go-ahead from the user.

## Permission note

Runs compound SSH/bash commands. To avoid permission prompts, start Claude with
`claude --dangerously-skip-permissions`.

## Target & known layout (verified 2026-06-14 — trust this over CLAUDE.md, which describes the local stack)

- **SSH:** `root@138.201.88.30` (key auth, `~/.ssh/id_ed25519`). Host `ubuntu-4gb-fsn1-1`.
- **Repo:** `/root/AI_Trading_Bot`, branch `master`. Python venv is **`venv/`** (NOT `.venv/`).
- **Engine:** runs under **systemd** as `hl-trading-bot.service` (enabled at boot, auto-restarts on crash/reboot) → `venv/bin/python scripts/run_hl.py`. NOT dockerized. Canonical check `systemctl is-active hl-trading-bot`; logs go to the **journal** (`journalctl -u hl-trading-bot`); restart/deploy = `systemctl restart hl-trading-bot`.
- **Docker:** runs **only Redis** (container `ai_trading_bot-redis-1`). Host `redis-cli` works (port exposed) — use it directly, no `docker exec` needed.
- **Dashboard:** `hl-dashboard-api.service` (systemd) runs uvicorn `dashboard_api.main:app` on `0.0.0.0:8000`, serving the API + built frontend (`dist/`). ⚠️ `/api/health` is **auth-gated** (returns `401 {"detail":"Not authenticated"}` to an unauthenticated curl — that is **HEALTHY, not down**; confirmed 2026-06-18). Judge the dashboard by the **:8000 listener** plus the HTTP status code: `200/401/403` all mean it is serving, only `000`/timeout means down. For agent liveness trust the Redis `system:health:hl_*` heartbeats below — never the dashboard's own agent list (it reads the Polymarket keys and false-negatives the HL agents).
- **Infra layer:** if the `hetzner` MCP is loaded, optionally do a quick read-only sanity (server `ubuntu-4gb-fsn1-1` is `running`, no unexpected reboot/rebuild). NEVER call a mutating Hetzner tool from this command.

## Arguments — /vps $ARGUMENTS

- empty — full review (repo freshness + runtime health)
- `repo` — git freshness only
- `health` — runtime health only (engine, redis, halts, heartbeats)
- `logs` — full review + tail recent engine journal and surface errors

## Step 1 — Remote probe (read-only)

```bash
ssh -o ConnectTimeout=10 -o BatchMode=yes root@138.201.88.30 'bash -s' <<'EOS'
set +e
cd /root/AI_Trading_Bot || echo "repo MISSING at /root/AI_Trading_Bot"
echo "### REPO FRESHNESS ###"
git fetch origin --quiet 2>/dev/null
echo "branch:        $(git rev-parse --abbrev-ref HEAD)"
echo "local HEAD:    $(git log -1 --oneline)"
echo "origin/master: $(git log -1 --oneline origin/master)"
echo "ahead/behind:  $(git rev-list --left-right --count origin/master...HEAD) (origin<->HEAD)"
echo "HEAD date:     $(git log -1 --format=%cI)"
echo "dirty files:   $(git status --porcelain | wc -l | tr -d ' ')"
git status --porcelain | head -10
echo
echo "### ENGINE (systemd hl-trading-bot.service; expect exactly ONE proc) ###"
echo "active: $(systemctl is-active hl-trading-bot)  enabled: $(systemctl is-enabled hl-trading-bot)  restarts: $(systemctl show -p NRestarts --value hl-trading-bot)  since: $(systemctl show -p ActiveEnterTimestamp --value hl-trading-bot)"
pgrep -af run_hl.py || echo "run_hl.py: NOT RUNNING"
echo "host run_hl.py count (expect 1): $(pgrep -fc run_hl.py)"
echo
echo "### DASHBOARD (systemd hl-dashboard-api.service) ###"
echo "active: $(systemctl is-active hl-dashboard-api)  enabled: $(systemctl is-enabled hl-dashboard-api)"
echo "listener :8000: $(ss -ltn 2>/dev/null | grep -qE ':8000\b' && echo UP || echo NO-LISTENER)"
echo "api health HTTP: $(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://localhost:8000/api/health)  (200=ok · 401/403=up+auth-gated · 000=DOWN)"
echo
echo "### DOCKER (expect only redis) ###"
docker ps --format '{{.Names}}  {{.Status}}'
echo "hl_engine container (must be ABSENT — dual-engine double-executes every signal):"
docker ps --format '{{.Names}}' | grep -i hl_engine && echo "  *** DUAL ENGINE — FLAG LOUDLY ***" || echo "  none (good)"
echo
echo "### REDIS HOT STATE ###"
echo "ping:        $(redis-cli ping)"
echo "engine lock: $(redis-cli get hl:engine:lock)"
echo "kill_switch: '$(redis-cli get hl:kill_switch)'  reason: '$(redis-cli get hl:kill_switch:reason)'  (empty or 0 = not halted)"
echo "data_stale:  $(redis-cli get system:data_stale)  (0 = fresh)"
echo "breaker:     tripped_at='$(redis-cli hget hl:circuit_breaker:state tripped_at)'  rejects=$(redis-cli hget hl:circuit_breaker:state consecutive_rejects)  (hash; empty tripped_at = NOT tripped)"
echo "realized_pnl:$(redis-cli get hl:executor:realized_pnl)"
echo "positions:   $(redis-cli get hl:executor:positions)"
echo "heartbeats (system:health:*):"
for k in $(redis-cli --scan --pattern 'system:health:*'); do echo "  $k = $(redis-cli get "$k")"; done
echo "hl features fresh:"
for k in $(redis-cli --scan --pattern 'hl:features:*:latest'); do echo "  $k"; done
echo
echo "### NIGHTLY ANALYSES ###"
YESTERDAY=$(TZ=Europe/Amsterdam date -d yesterday +%Y-%m-%d)
TODAY=$(TZ=Europe/Amsterdam date +%Y-%m-%d)
echo "yesterday (Amsterdam): $YESTERDAY   today: $TODAY"
echo "hl-daily-analysis  timer last run: $(systemctl show hl-daily-analysis.timer  -p LastTriggerUSec --value 2>/dev/null || echo 'timer not found')"
echo "hl-daily-analysis  service result: $(systemctl show hl-daily-analysis.service -p Result --value 2>/dev/null || echo 'not found')"
echo "hl-edge-gate-replay timer last run: $(systemctl show hl-edge-gate-replay.timer  -p LastTriggerUSec --value 2>/dev/null || echo 'timer not found')"
echo "hl-edge-gate-replay service result: $(systemctl show hl-edge-gate-replay.service -p Result --value 2>/dev/null || echo 'not found')"
echo ""
echo "P&L snapshot redis key hl:daily_analysis:$YESTERDAY:"
redis-cli get "hl:daily_analysis:$YESTERDAY"
echo ""
echo "Edge-gate replay CSV (data/edge_gate_replay.csv — header + last 5 rows):"
if [ -f data/edge_gate_replay.csv ]; then
  head -1 data/edge_gate_replay.csv
  tail -5 data/edge_gate_replay.csv
else
  echo "  not found (replay has not run yet, or check HL_SQLITE_PATH env)"
fi
echo ""
echo "Daily analysis journal (last 10 lines):"
journalctl -u hl-daily-analysis --no-pager -n 10 2>&1
echo "Edge-gate replay journal (last 10 lines):"
journalctl -u hl-edge-gate-replay --no-pager -n 10 2>&1
EOS
```

For `/vps logs`, also tail the engine journal (systemd captures stdout/stderr):

```bash
ssh -o ConnectTimeout=10 -o BatchMode=yes root@138.201.88.30 \
  'journalctl -u hl-trading-bot --no-pager -n 150' 2>&1 | tail -150
```

Surface any tracebacks / repeated ERROR lines; quote the worst few.

## Step 2 — Interpret

- **Heartbeats:** `system:health:hl_*` are written ~1s. Healthy < 10s old, warn 10–30s, critical > 30s / missing. Expect `hl_data_pipeline`, `hl_ta`, `hl_risk`, `hl_executor` (+ monitor). If a value is an epoch, age it against the box clock.
- **"Latest code" is two conditions:** HEAD == origin/master **AND** the service restarted since the latest relevant commit. The engine is a long-running systemd process with no source mount, so a current checkout with an old (un-restarted) process is still running old code — compare the lock's `started_at` (or `systemctl ... ActiveEnterTimestamp`) to the `HEAD date`. If the engine started *before* the latest commit, flag "restart needed to pick up latest."
- **Halted** if `kill_switch` == 1, `data_stale` == 1, or the breaker is tripped. `hl:circuit_breaker:state` is a **hash** (read with `hget`, never `get` — `get` returns `WRONGTYPE`): tripped ⇔ non-empty `tripped_at`. `consecutive_rejects` / `slippage_history` / `flatten_count` are informational, not halt conditions.
- **Nightly analyses:**
  - Timer `Result: success` = ran cleanly. Anything else (`failed`, `not found`) = investigate journal for root cause.
  - **P&L snapshot** (`hl:daily_analysis:YYYY-MM-DD`): JSON — pull out `summary.netPnlUsd`, `summary.winRate`, `summary.trades`, `sharpe`, and `avgHoldSec`. A quiet day (no trades) writes an all-zero snapshot; that is normal.
  - **Edge-gate replay CSV** (`shipped_net_usd` column): the leading performance indicator for entry quality. Trend direction is what matters: climbing toward / holding above 0 means the kept entries have statistical edge; flat or negative means the gate is still not filtering enough drag. `trend_continuation_net_usd` isolates the hl_trend_continuation setup — a persistently negative value flags that setup as a bleeder to watch.
  - Show the last 5 rows so the user can read the direction at a glance.

## Step 3 — Verdict (print this)

```
# VPS Health — <date> <time UTC>   (ubuntu-4gb-fsn1-1 / 138.201.88.30)

## On latest code?   [YES / NO]
- Deployed HEAD: <sha oneline>   origin/master: <sha oneline>   behind: <N>
- Service restarted since latest commit? [yes / NO — `systemctl restart hl-trading-bot` to pick up <sha>]
- Working tree: [clean / <N> dirty files: <list>]

## Fully up?         [YES / NO / DEGRADED]
- Engine:     hl-trading-bot.service [active/inactive] · run_hl.py pid <pid> · exactly one? [yes / DUAL-ENGINE]
- Lock:       held by <hostname/pid>  [matches running engine? y/n]
- Redis:      [UP / DOWN]
- Dashboard:  hl-dashboard-api [active/inactive] · :8000 listener [UP / NO-LISTENER] · /api/health HTTP [200 ok / 401 up+auth-gated / 000 DOWN]  (ignore its HL agent list — false negatives)
- Halts:      kill_switch [clear/SET:<reason>] · breaker [clear / TRIPPED:<tripped_at>] · data_stale [0 fresh / 1 HALTED]
- Heartbeats: <N> agents, oldest <age>s  [all fresh / stale: <which>]
- Features:   <N> symbols fresh · realized_pnl <usd> · open positions <n>

## Nightly analyses (ran ~23:55–23:58 Amsterdam last night)
- P&L analysis (hl-daily-analysis):    [ran OK / FAILED / timer not found]
- Edge-gate replay (hl-edge-gate-replay): [ran OK / FAILED / timer not found]
- Yesterday P&L: trades=<N>  win_rate=<X>%  net=$<±X.XX>  sharpe=<X.XXX>  avg_hold=<N>s
  [profitable / breakeven / losing day]
- Edge-gate trend (shipped_net_usd last ≤5 days):
  <date>  net=$<X>  kept=<N>/<total>
  ...
  → [climbing toward edge / holding net-positive / still negative — watch trend_continuation setup]

## Action items (most urgent first)
- ...
(Report only. Propose fixes; apply nothing without the user's go-ahead.)
```

## Gotchas

- **Exactly ONE engine.** A systemd `run_hl.py` *and* an `hl_engine` Docker container both running double-executes every signal (2026-06-12 incident). The probe checks both — flag loudly if both appear.
- **Dirty files on the box** are config drift not in git; they vanish on a clean redeploy. List them so the user decides whether to commit or discard. (`hl_fills.db` untracked is runtime data, not drift.)
- **Restart to deploy:** to pick up new commits, restart the service on the box — `systemctl restart hl-trading-bot` (code is not hot-reloaded). This command only reports; it never restarts.
