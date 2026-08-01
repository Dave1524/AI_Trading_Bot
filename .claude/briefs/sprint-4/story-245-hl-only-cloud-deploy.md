# Brief: HL-only cloud deployment — Hetzner CPX11 + Vercel dashboard
**Spec:** Follow-up to Story 241  **Track:** Shared ops  **Date:** 2026-06-11

> Deploy only the Hyperliquid stack to a Hetzner CPX11 (€6.49/month). Skip all seven Polymarket agents. The result is a 24/7 paper-mode HL engine that accumulates trade history and feeds the learning pipeline without requiring a laptop to stay on.

## Context

Story 241 delivered the full-stack cloud compose and all config seams (`REDIS_URL`, `VITE_API_BASE_URL`, `DASHBOARD_CORS_ORIGINS`). This story cuts the scope to HL-only for the initial cloud deploy, deferring Polymarket until it is ready for cloud. Three services cover the full HL stack: `redis`, `hl_engine`, `dashboard_api`.

There are two uncommitted fixes on `master` that must be committed before building the image:
- `src/agents/hl_risk_agent.py` — `_claim_approval_once` duplicate approval deduplication
- `frontend/components/hyperliquid/TradingViewTerminalChart.tsx` — auto-scale on symbol switch
- Their corresponding test files

Commit these first so the cloud image includes both fixes.

## Acceptance criteria

- A `docker-compose.hl.yml` file runs `redis`, `hl_engine`, and `dashboard_api` only — no Polymarket agents start.
- `docker compose -f docker-compose.hl.yml up -d --build` is the single deploy command on the Hetzner host.
- `hl:executor:positions`, `hl:trade_log:*`, and `hl_trading.db` survive `docker compose -f docker-compose.hl.yml down && up -d` (volume persistence).
- `/api/health` reports heartbeats for `hl_data_pipeline`, `hl_ta`, `hl_risk`, `hl_executor`.
- The Vercel dashboard loads and its browser network calls target `VITE_API_BASE_URL` (the Hetzner API host), not `localhost`.
- No venue API key or secret appears in git, build logs, frontend bundle, or public env output.
- Paper mode only. No live order path is enabled.

## Key implementation changes

### 1. Commit uncommitted fixes

Commit `src/agents/hl_risk_agent.py` + `tests/unit/test_hl_risk_agent.py` and `frontend/components/hyperliquid/TradingViewTerminalChart.tsx` + its test file as a single `fix(hl): duplicate approval dedup + chart auto-scale on symbol switch` commit before any compose work.

### 2. Create `docker-compose.hl.yml`

New file at repo root. Three services only: `redis`, `hl_engine`, `dashboard_api`. Copy them verbatim from `docker-compose.yml` with these adjustments:

- Set `name: ai_trading_bot_hl` to avoid project-name collision if the full compose is ever run on the same host.
- `hl_engine`: add `HL_API_KEY: ${HL_API_KEY}` and `HL_API_SECRET: ${HL_API_SECRET}` to the environment block so the runner picks up venue credentials from the host env / secret store. Keep all existing env vars (`REDIS_URL`, `MODE`, `PYTHONPATH`, `HL_SQLITE_PATH`).
- `dashboard_api`: the `.:/workspace:ro` mount uses `.` which resolves to the current working directory at `up` time — this is correct on the cloud host as long as `docker compose` is run from the repo root. No change needed, but document this in the file header comment.
- Remove the `.cursor` debug-log mount from `executor_agent` — it is not present in `hl_engine`, no action needed.
- Keep both named volumes (`redis_data`, `sqlite_data`) in the `volumes:` block.
- Keep `restart: unless-stopped` on all three services.

### 3. Add `scripts/deploy-hl-cloud.sh`

Thin convenience wrapper:

```bash
#!/usr/bin/env bash
set -euo pipefail
# Run from repo root on the Hetzner host after cloning and setting env vars.
docker compose -f docker-compose.hl.yml pull 2>/dev/null || true
docker compose -f docker-compose.hl.yml up -d --build
docker compose -f docker-compose.hl.yml ps
```

Mark executable (`chmod +x`). No logic — just the canonical deploy command plus a status print.

### 4. Vercel frontend deploy

No code changes needed — Story 241 already wired `VITE_API_BASE_URL`. The deploy step is operational:

```
VITE_API_BASE_URL=https://<hetzner-host-ip-or-domain>:8000/api
```

Set this in the Vercel project's environment variables (Production), then trigger a redeploy. The Vite build bakes the URL into the static bundle at build time.

### 5. CORS on the Hetzner host

Set on the host before starting the stack:

```bash
export DASHBOARD_CORS_ORIGINS=https://<your-vercel-domain>.vercel.app
```

Or inject via a `.env` file at the repo root (add `.env` to `.gitignore` — it is already there):

```
DASHBOARD_CORS_ORIGINS=https://<your-vercel-domain>.vercel.app
HL_API_KEY=<key>
HL_API_SECRET=<secret>
```

## Interfaces

```
HL_API_KEY, HL_API_SECRET
  New env vars on hl_engine service. Injected from host env or .env file.
  Never committed.

docker-compose.hl.yml
  New file. HL-only compose. The canonical deploy artifact for the CPX11 host.

scripts/deploy-hl-cloud.sh
  New script. Single-command deploy wrapper.
```

No new Redis keys. No new Python interfaces.

## Test plan

- `make lint`
- `make test-hl`
- `npm run test:ui`
- Local smoke: `docker compose -f docker-compose.hl.yml up -d --build`
  - `docker compose -f docker-compose.hl.yml ps` — all three services healthy
  - `curl http://localhost:8000/api/health` — heartbeats for all four HL agents
  - `redis-cli keys "system:health:hl_*"` — four keys present
  - `docker compose -f docker-compose.hl.yml down && docker compose -f docker-compose.hl.yml up -d` — `hl_trading.db` survives; Redis keys survive
- Cloud smoke (after deploy to Hetzner CPX11):
  - `docker compose -f docker-compose.hl.yml ps` on host — all healthy
  - `curl https://<host>:8000/api/health` from local machine
  - Vercel dashboard loads; browser DevTools Network tab shows calls to `<host>:8000/api/*` (not localhost)
  - No HL_API_KEY or HL_API_SECRET in `docker compose -f docker-compose.hl.yml config` output (they should appear as the resolved values — verify they are not accidentally empty)
  - After ~5 minutes: `hl:executor:positions` key exists in Redis; `hl_trading.db` has rows in `hl_trade_journal`

## Out of scope

- Polymarket agents — deferred until Polymarket is cloud-ready.
- TLS / reverse proxy (nginx, Caddy) — the 8000 port is HTTP for now; add TLS as a follow-up if the Vercel→Hetzner connection needs HTTPS.
- Custom domain — use the Hetzner public IP or Hetzner DNS for the initial deploy.
- Managed Redis or Postgres — co-located Redis and SQLite are the intended storage for paper mode.
- Live trading — paper mode only.

## Risk flags

- **Port 8000 open on public IP**: the Hetzner host will expose the dashboard API publicly. Add a firewall rule (Hetzner Cloud Console → Firewall) to restrict port 8000 to known IPs or at minimum add an `API_KEY` header check before going live if the endpoint is sensitive.
- **`.env` on the host**: if using a `.env` file for secrets, verify it is not world-readable (`chmod 600 .env`).
- **`docker-compose.hl.yml` project name**: use `name: ai_trading_bot_hl` to avoid accidental `docker compose down` against the wrong project if the full compose is ever tested on the same host.
- **`start_period: 90s` on `hl_engine`**: the health check will report `starting` for 90 seconds after boot — this is expected (candle backfill replay). Do not restart the service during this window.

## Definition of done

- Uncommitted fixes committed to `master`.
- `docker-compose.hl.yml` at repo root, `scripts/deploy-hl-cloud.sh` executable.
- Local smoke passes (all three services healthy, Redis heartbeats, SQLite survives restart).
- Hetzner CPX11 running the stack in paper mode 24/7.
- Vercel dashboard reading the Hetzner API.
- No secrets in git or build output.
