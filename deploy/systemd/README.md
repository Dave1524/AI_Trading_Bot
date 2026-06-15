# HL end-of-day trade analysis — systemd timer (VPS)

Runs `scripts/analyze_hl_daily.py` once a day, near the end of the Europe/Amsterdam
day. It writes a frozen JSON snapshot to Redis (`hl:daily_analysis:{YYYY-MM-DD}`)
and upserts a flat row into `data/daily_analysis.csv`. The dashboard endpoint
`GET /api/hl/daily-analysis` serves that snapshot (and recomputes live for the
current, not-yet-snapshotted day).

The job is **process-isolated** from the trading engine: it runs as its own
oneshot unit, only reads SQLite/Redis, and on any error exits non-zero (logged by
systemd) without touching the bot. A day with no trades still produces an all-zero
snapshot.

## Why systemd, not the Mac

systemd does not exist on macOS — this timer is the **VPS deployment artifact**.
For local/manual runs on the Mac, just invoke the script (see "Run on demand").

## Day-boundary semantics

The script always computes the **current Amsterdam day** (`--date` overrides).
Firing at 23:55 Amsterdam captures that day ~complete. Because the script derives
the Amsterdam window itself, a late or jittered fire is still correct as long as it
lands inside the intended Amsterdam day. If you cannot use the `OnCalendar`
timezone suffix (systemd < v252), set the **server** timezone to Europe/Amsterdam
instead (see the note in the `.timer`).

## Environment & timezone (ADR-006)

This unit (and the engine + dashboard units) run with `Environment=TZ=UTC`, so the
**process** timezone is UTC on every box regardless of the host OS — dev
(macOS/Amsterdam) and prod (VPS/UTC) behave identically. Human-facing times and the
Amsterdam trading-day boundary are applied explicitly in code via `APP_TZ` (default
`Europe/Amsterdam`), **not** via the OS clock — so do NOT set the server timezone to
Amsterdam. The `OnCalendar=… Europe/Amsterdam` suffix needs systemd ≥ v252 (the VPS
has it; verify with `systemctl --version`).

## Install

1. The `.service` is pre-filled for the live VPS layout (`/root/AI_Trading_Bot`,
   `venv/`, run as root alongside `hl-trading-bot.service`). Adjust the paths only
   if your checkout differs.
2. Install and enable:

   ```sh
   sudo cp deploy/systemd/hl-daily-analysis.service /etc/systemd/system/
   sudo cp deploy/systemd/hl-daily-analysis.timer   /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now hl-daily-analysis.timer
   systemctl list-timers hl-daily-analysis.timer
   ```

3. Smoke-test the job immediately (does not wait for 23:55):

   ```sh
   sudo systemctl start hl-daily-analysis.service
   journalctl -u hl-daily-analysis.service -n 40 --no-pager
   ```

## Verify

```sh
redis-cli get "hl:daily_analysis:$(TZ=Europe/Amsterdam date +%F)"
tail -n 5 data/daily_analysis.csv
curl -s localhost:8000/api/hl/daily-analysis | jq .summary
```

## Run on demand (local Mac / dev)

```sh
PYTHONPATH=src .venv/bin/python scripts/analyze_hl_daily.py            # today
PYTHONPATH=src .venv/bin/python scripts/analyze_hl_daily.py --date 2026-06-12
```

(On the VPS the venv is `venv/`, not `.venv/`.)

## Making the endpoint live

The timer only writes Redis + CSV; the `GET /api/hl/daily-analysis` route is served
by the dashboard process, which must include this code:

- **VPS** (target): the dashboard is the `hl-dashboard-api` **systemd host service**
  running from source — `git pull && sudo systemctl restart hl-dashboard-api`.
  No docker build involved.
- **Local docker-compose stack**: `dashboard_api` runs from a built image with no
  source mount — `docker compose build dashboard_api && docker compose up -d
  dashboard_api`.

Either way the timer writes the snapshot regardless, since it runs against the same
Redis/SQLite the engine uses.

---

# HL edge-vs-cost gate replay — systemd timer (VPS)

Runs `scripts/replay_edge_gate.py` once a day, just after the EOD analysis, as the
**entry-side leading indicator** for the 2026-06-15 edge/trail/confidence fixes
(`Docs/HL-Edge-Trail-Entry-AB-Runbook.md`). It recomputes, over realized `hl_fills`,
what each candidate entry gate WOULD have kept and what the kept book nets in $ —
an entry the gate rejects was never taken, so there is no live counterfactual; this
offline replay is the substitute. Prints the §4 what-if table to the journal and
appends one daily-trend row to `data/edge_gate_replay.csv`.

Read-only and process-isolated from the engine (SQLite only; no Redis writes, no
executor calls). A day with no fills still appends an all-zero trend row.

**Prerequisite:** the replay script ships with the edge/trail/confidence branch — it
must be deployed (`git pull` on the VPS) before the timer can fire. Until then the
unit would exit non-zero (script not found).

## Install

```sh
sudo cp deploy/systemd/hl-edge-gate-replay.service /etc/systemd/system/
sudo cp deploy/systemd/hl-edge-gate-replay.timer   /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now hl-edge-gate-replay.timer
systemctl list-timers hl-edge-gate-replay.timer
```

## Smoke-test + verify

```sh
sudo systemctl start hl-edge-gate-replay.service            # runs now, no wait for 23:58
journalctl -u hl-edge-gate-replay.service -n 60 --no-pager  # the §4 what-if table
tail -n 5 /root/AI_Trading_Bot/data/edge_gate_replay.csv    # the daily trend
```

**Read it:** `shipped_net_usd` climbing to / holding above 0 over successive days is
the signal the surviving entries have edge; `trend_continuation_net_usd` is the
bleeder to watch. For a windowed view, run on demand with `--since-ms <ms>`.

## Run on demand (local Mac / dev)

```sh
PYTHONPATH=src .venv/bin/python scripts/replay_edge_gate.py --since-ms $(($(date +%s)*1000 - 86400000*7))
```

(On the VPS the venv is `venv/`, not `.venv/`.)
