# DOC-011 — Environments (Development vs Production)

**Status:** Living
**See also:** [ADR-006](ADRs/ADR-006-timezone-and-environments.md) (timezone + environment policy), [deploy/systemd/README.md](../deploy/systemd/README.md), `/vps` command.

PolyScalper runs in exactly two environments. They must behave identically except for the data they touch and the credentials they hold — same code, same timezone semantics, same day boundaries.

## The two environments

| | **Development** | **Production** |
|---|---|---|
| `APP_ENV` | `development` (default) | `production` |
| Host | local workstation (macOS) | Hetzner VPS `138.201.88.30` (`ubuntu-4gb-fsn1-1`) |
| OS timezone | whatever the laptop is (e.g. Europe/Amsterdam) | `Etc/UTC` |
| **Process timezone** | **`TZ=UTC`** (forced) | **`TZ=UTC`** (forced) |
| Display timezone (`APP_TZ`) | `Europe/Amsterdam` | `Europe/Amsterdam` |
| Role | code, tests, dry-runs | **canonical** live paper trading |
| Engine / dashboard | manual `run_hl.py` / docker-compose | **systemd** `hl-trading-bot` / `hl-dashboard-api` |
| Canonical DB | local `data/hl_trading.db` (often stale) | VPS `data/hl_trading.db` (source of truth) |
| Redis | local docker `ai_trading_bot-redis-1` | VPS docker `ai_trading_bot-redis-1` |

**Rule of thumb:** production is the source of truth for *live data*; development is the source of truth for *code*. Never read "today's trades" from the local box — query the VPS (see `/vps`).

## Timezone policy (ADR-006)

1. **Store and compute in UTC.** All timestamps are epoch-ms UTC. Use `datetime.now(timezone.utc)` / `time.time()` — never naive `datetime.now()` or `datetime.fromtimestamp(x)` without `tz=`.
2. **Pin the process to UTC** (`TZ=UTC`) in *both* environments so any remaining naive call is UTC everywhere. This makes dev == prod regardless of the laptop's OS timezone.
3. **Convert to the display zone only at the edges.** `config.app_timezone.display_tz()` (driven by `APP_TZ`, default `Europe/Amsterdam`) is the single source for human-facing times — dashboard responses, log lines, the TUI, the frontend. Times shown to a human carry their zone label.
4. **The canonical trading day is `Europe/Amsterdam`** — caps/resets and the EOD report share one Amsterdam-day boundary (Phase 2 of the clock-tz fix migrates the cap sites onto the shared helper). DST means a trading day is 23h/25h on switch days; this is accepted.

## Environment variables

| Var | Dev default | Prod | Purpose |
|---|---|---|---|
| `APP_ENV` | `development` | `production` | environment selector (`config.environment`) |
| `APP_TZ` | `Europe/Amsterdam` | `Europe/Amsterdam` | display + trading-day zone (`config.app_timezone`) |
| `TZ` | `UTC` (set by Makefile run targets) | `UTC` (systemd `Environment=TZ=UTC`) | process timezone — keeps naive calls UTC |
| `REDIS_URL` / `POLYSCALPER_REDIS_*` | local | local-on-box | Redis connection |
| `HL_SQLITE_PATH` | `data/hl_trading.db` | `data/hl_trading.db` | HL SQLite path |

`.env.example` documents these; copy to `.env` for local dev (`.env` is gitignored).

## Deploy parity

systemd units under `deploy/systemd/` are the **source of truth** for how production runs (paths, `Environment=` lines). To change prod runtime config, edit the committed unit, copy it to the box, `daemon-reload`, and restart the service — do not hand-edit units only on the VPS. (Note: as of this writing only the EOD analysis units are committed; the engine + dashboard units should be added next so prod is fully reproducible from the repo.)
