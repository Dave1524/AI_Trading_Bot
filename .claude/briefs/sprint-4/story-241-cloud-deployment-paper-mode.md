# Brief: Cloud deployment, paper mode — persistent engine host + Vercel dashboard (Story 241)
**Spec:** Notion Sprint 4 / Story 241  **Track:** Shared ops  **Date:** 2026-06-10

> Run the engine off the laptop in paper mode only. Use a provider-neutral, Docker-compatible always-on host for the engine/API/Redis/SQLite volumes. Use Vercel only for the Vite dashboard. No live order placement ships in this story.

## Acceptance criteria

Verbatim from the story, refined against the repo:
- Engine runs continuously on a persistent host via the existing Docker stack and survives restarts.
- Redis is co-located with the engine in the same host/region for latency.
- SQLite is on persistent volumes; Polymarket and HL trade history survive redeploys.
- Dashboard is deployed on Vercel and reads the engine API.
- Venue API keys and secrets are injected via the host/Vercel secret stores, never committed.
- Heartbeats and dashboard health confirm the cloud stack is healthy.
- Paper mode only. No live order is placed and no live toggle is introduced here.

## Key implementation changes

- Add a provider-neutral deployment path for the engine host:
  - Keep the current `docker-compose.yml` topology as the base.
  - Add an HL service, or equivalent Compose runner, for `python scripts/run_hl.py` so the HL engine is part of the always-on cloud stack rather than a manual terminal process.
  - Keep Redis in the same Compose project and persist it through the existing `redis_data` volume.
  - Persist Polymarket SQLite under `sqlite_data:/workspace/data`; persist HL SQLite at `data/hl_trading.db` through the same or a named HL volume.
  - Use restart policies and health checks for Redis, dashboard API, and long-lived agents.
- Fix cloud config seams before deployment:
  - `scripts/run_hl.py` must use loaded Redis config / `REDIS_URL`, not `RedisClient(RedisConfig())`.
  - `frontend/api/client.ts` must read `import.meta.env.VITE_API_BASE_URL ?? "/api"` so local builds still use `/api` and Vercel can call the remote engine API.
  - Configure CORS on `src/dashboard_api/main.py` from env for Vercel origin instead of relying only on permissive local defaults if the deployment requires tighter origin control.
- Split deployment responsibilities:
  - Engine host: agents, Redis, SQLite volumes, FastAPI dashboard API.
  - Vercel: static Vite frontend only.
  - Vercel env: `VITE_API_BASE_URL=https://<engine-api-host>/api`.
  - Engine host secrets: venue keys, OpenRouter key, Redis credentials if used.

## Interfaces

```text
VITE_API_BASE_URL
  Frontend build env. Default local value: /api.
  Vercel value: https://<engine-api-host>/api.

REDIS_URL
  Runtime env for all engine services, including scripts/run_hl.py.
  Compose value: redis://redis:6379/0.

MODE=paper
  Required for deployed engine services in this story.
```

No new Redis keys. Any deployment-only config files must keep secrets out of the repo.

## Test plan

- `make lint`
- `make test-unit`
- `make test-hl` after `scripts/run_hl.py` Redis config changes.
- `npm run test:ui` after frontend API-base changes.
- Compose smoke:
  - `docker compose up -d --build`
  - `docker compose ps` shows Redis, API, Polymarket agents, and HL service running/restarting cleanly.
  - `/api/health` shows heartbeats for active agents.
  - Redis contains `system:health:*` keys and `system:data_stale` behaves normally.
  - SQLite files are created under mounted volume paths and survive `docker compose down && docker compose up -d`.
- Cloud smoke:
  - Engine host redeploy does not wipe Redis or SQLite volumes.
  - Vercel dashboard loads against `VITE_API_BASE_URL`.
  - No venue secret appears in git, build logs, frontend bundle, or public env.
  - Paper trade/log data is visible after restart.

## Out of scope

- Live trading, live-size configuration, capital cutover, managed Postgres, multi-region HA, and provider-specific IaC.
- Refactoring agent internals except for the minimal config seams required for cloud runtime.

## Risk flags

- Vercel cannot host the engine. Do not try to move daemon loops, WebSockets, Redis, or SQLite into serverless functions.
- A dashboard that works locally with `/api` will fail from Vercel unless `VITE_API_BASE_URL` is configurable.
- `scripts/run_hl.py` must not silently connect to localhost Redis in cloud.

## Definition of done

- Cloud deployment brief implemented in provider-neutral form.
- Engine stack runs in paper mode on an always-on host with persistent Redis/SQLite.
- Vercel frontend reads the remote API via `VITE_API_BASE_URL`.
- Health and trade persistence survive restart.
- No live order path is enabled.
