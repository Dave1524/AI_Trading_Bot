# Cloud Deployment: Paper Mode

Story 241 makes the stack ready for a provider-neutral always-on engine host and a Vercel-hosted Vite dashboard. This is paper mode only. Do not enable live trading or add a live toggle as part of this path.

## Deployment Split

- Engine host: Docker Compose, agents, Hyperliquid runner, dashboard API, Redis, and SQLite volumes.
- Redis: co-located in the same Compose project as the engine services.
- SQLite: persisted through the `sqlite_data` named volume at `/app/data`.
- Vercel: static Vite dashboard only.

## Engine Host

Use any persistent Docker-compatible host with durable named volumes. The base command is:

```bash
docker compose up -d --build
```

Required runtime environment:

```bash
MODE=paper
REDIS_URL=redis://redis:6379/0
DASHBOARD_CORS_ORIGINS=https://<vercel-dashboard-host>
```

Optional LLM/venue variables such as `POLYSCALPER_OPENROUTER_API_KEY` should be injected by the host runtime or secret store. The base Compose file does not load `.env` into services by default, so rendered Compose config does not print local secrets.

The Compose stack includes:

- `redis` with `redis_data:/data`
- Polymarket paper-mode agents
- `hl_engine` running `python scripts/run_hl.py`
- `dashboard_api` on port `8000`
- `sqlite_data:/app/data` for `polyscalper.db` and `hl_trading.db`
- Heartbeat-based health checks for Redis, the dashboard API, Polymarket agents, and `hl_engine`

The HL runner honors `REDIS_URL` through the shared config loader and writes SQLite to `HL_SQLITE_PATH` when set. Compose sets:

```bash
HL_SQLITE_PATH=/app/data/hl_trading.db
```

## Dashboard On Vercel

Deploy the Vite frontend as a static app. Set this Vercel build environment variable:

```bash
VITE_API_BASE_URL=https://<engine-api-host>/api
```

Local development can keep the default:

```bash
VITE_API_BASE_URL=/api
```

## Secrets

Do not commit secrets. Inject venue keys, OpenRouter keys, Redis credentials, and host-specific values through the host or Vercel secret store.

Only `VITE_*` variables are exposed in the browser bundle. Never put private keys in `VITE_*`.

## Smoke Checks

Engine host:

```bash
docker compose ps
curl https://<engine-api-host>/api/health
```

Verify:

- Redis, `dashboard_api`, paper agents, and `hl_engine` are healthy or restarting cleanly.
- `/api/health` reports fresh heartbeats for active agents.
- Redis contains `system:health:*`.
- `/app/data/polyscalper.db` and `/app/data/hl_trading.db` exist inside services using `sqlite_data`.
- Data persists across `docker compose down && docker compose up -d`.

Dashboard:

- The Vercel dashboard loads without calling `/api` on the Vercel domain.
- Browser network calls target `VITE_API_BASE_URL`.
- No venue secret appears in git, logs, or frontend assets.
