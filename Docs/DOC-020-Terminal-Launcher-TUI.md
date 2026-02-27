# DOC-020: Terminal Launcher & TUI Dashboard

**Purpose:** Documents `scripts/start.sh` and `scripts/tui_dashboard.py` — the primary terminal entry point and live monitoring dashboard for PolyScalper AI.

**References:** DOC-008 (Developer Setup), SPEC-008 (Dashboard/Monitoring), DOC-002 (Architecture)

---

## 1. Overview

Two scripts form the terminal entry point:

| Script | Purpose |
|--------|---------|
| `scripts/start.sh` | Pre-flight checks → optional tutorial → Docker startup → TUI |
| `scripts/tui_dashboard.py` | Live Rich TUI: polls Redis + dashboard API every 2s |

Entry points:
```bash
./scripts/start.sh   # full launch
make start           # same via Makefile
make tui             # open TUI only (containers must already be running)
```

---

## 2. `scripts/start.sh`

### Startup Sequence

```
[1/4] Checking prerequisites...
[2/4] Starting Docker services...
[3/4] Waiting for agents to report heartbeats...
[4/4] Launching terminal dashboard...
```

**Step 1 — Pre-flight checks:**
- Docker daemon running (`docker info`)
- `docker-compose.yml` present in project root
- `.env` present (warns if missing, non-fatal)
- `OPENROUTER_API_KEY` in `.env` (warns if missing, narrative agent degrades gracefully)

**Step 2 — Docker startup:**
- Detects already-running containers → skips startup entirely if any are running
- Normally runs `docker compose up -d` (no rebuild)
- Only rebuilds if `--build` flag is passed **or** no image exists yet (first run)
- Polls `docker compose ps` every 1s, times out after 60s

**Step 3 — Heartbeat wait:**
- Checks `system:health:{agent}` in Redis for each of the 6 agents
- Times out after 30s (warns, does not halt)

**Step 4 — Launches TUI** via `exec "$PYTHON" scripts/tui_dashboard.py`

### Python Resolution

The script resolves the Python interpreter in priority order:
1. `.venv/bin/python` (project venv)
2. `python3`
3. `python`
4. Hard error if none found

### Flags

| Flag | Effect |
|------|--------|
| `--tutorial` | Force-show 5-page interactive tutorial before startup |
| `--no-tutorial` | Skip tutorial even on first run |
| `--no-tui` | Start system but do not launch TUI; prints service URLs |
| `--build` | Force Docker image rebuild before starting |
| `--stop` | Run `docker compose down` and exit |
| `--logs <agent>` | Tail logs for a specific agent (`docker compose logs -f`) |

### Tutorial

Shown automatically on first run (marker file: `.tutorial_seen` in project root).
Five pages covering: what the system is, the 6 agents, how to read the TUI, safety thresholds, and how to stop. Advance with Enter.

Force replay at any time:
```bash
./scripts/start.sh --tutorial
```

### Dev Server Compatibility

**Important:** `--build` is intentionally **not** the default. Running `docker compose up --build` on every invocation tears down and recreates all containers, which interrupts any locally-running dev services (e.g. a local uvicorn on port 8000 used as a Vite proxy target).

Normal launches use `docker compose up -d` and leave existing containers untouched. Only use `--build` when agent source code has changed and a fresh image is needed:

```bash
./scripts/start.sh --build   # rebuild images, then start
```

---

## 3. `scripts/tui_dashboard.py`

A Python terminal dashboard built with `rich.live.Live`. Refreshes every 2 seconds. Exits cleanly on `q` or Ctrl+C; containers are never stopped by the TUI.

### Dependency

`rich>=13.0.0` is listed in `requirements.txt`. Install with:
```bash
pip install -r requirements.txt
```

### Data Sources

| Source | Keys / Endpoint | Data |
|--------|----------------|------|
| Redis | `system:health:{agent}` | Agent status + heartbeat timestamp |
| Redis | `system:data_stale` | Staleness flag ("1" = halt) |
| Redis | `pipeline:active_market_ids` | Current active market IDs |
| Redis | `signal:ta:{market_id}` (hash) | TA signal per market |
| Redis | `risk:portfolio` | Risk decision + reason |
| Redis | `learner:weights:current` (hash) | TA / narrative / learner weights |
| Redis | `system:llm:daily_spend` | LLM cost today |
| Redis | `system:mode` | PAPER or LIVE |
| HTTP | `GET localhost:8000/api/metrics` | Win rate, PnL, cost/trade, gate status |

Redis connection: `REDIS_URL` env var, default `redis://localhost:6379/0`.
API call: 5s timeout; gracefully shows "Dashboard API offline" if unreachable.

### Layout

```
 PolyScalper AI │ PAPER │ HH:MM:SS
╭── AGENTS ──────────────╮╭── MARKET SIGNALS ──────────────────────────╮
│ data_pipeline  RUNNING 1s││ btc-yes-5min-0225  YES  p=0.62  c=0.71  EV=+14bps │
│ ta             RUNNING 1s││ Risk: APPROVED                              │
│ risk           RUNNING 1s││ Active markets: 2                           │
│ executor       RUNNING 1s││ Weights: TA=1.00  Narr=0.00  Lrn=0.00     │
│ narrative      STARTING 3s│╰─────────────────────────────────────────────╯
│ learner        HALTED  8s│
╰────────────────────────╯
╭── TRADING METRICS (24h) ──────────────────────────────────────────────╮
│ Win rate: 52.3%  Trades: 847  PnL: +$12.45  Cost/trade: $0.003       │
│ LLM spend: $0.18/$1.00  Break-even: 51.7%  Gate: ✓ PAPER READY       │
╰───────────────────────────────────────────────────────────────────────╯
│ [q] quit  [l] docker logs  [t] tutorial  [r] refresh  │ Updated: HH:MM:SS │
```

### Agent Status Colours

| Status | Colour | Meaning |
|--------|--------|---------|
| `RUNNING` | Green | Healthy, heartbeat recent |
| `STARTING` / `INIT` | Yellow | Initialising |
| `PAUSED` | Yellow | Temporarily paused |
| `HALTED` | Red | Circuit breaker triggered (reason shown) |
| `STOPPED` / no heartbeat | Red | Container not running |

Heartbeat age (Hb column): green <5s, yellow <15s, red ≥15s.

### Stale Data Banner

When `system:data_stale == "1"`, the signals panel shows:
```
⚠  DATA STALE — TRADING HALTED
```

### Key Bindings

| Key | Action |
|-----|--------|
| `q` / Ctrl+C | Exit TUI (containers keep running) |
| `r` | Force immediate data refresh |
| `t` | Show tutorial inline (pauses live display) |
| `l` | Prompt for agent name, then tail Docker logs; Ctrl+C returns to TUI |

Key bindings run in a daemon thread using raw-mode stdin (`tty` / `termios`).

---

## 4. Makefile Targets

| Target | Command | Notes |
|--------|---------|-------|
| `make start` | `./scripts/start.sh` | Full launch |
| `make tui` | `$(PYTHON) scripts/tui_dashboard.py` | TUI only |

---

## 5. Simulating Failure States

```bash
# Trigger stale data banner
redis-cli SET system:data_stale 1
redis-cli SET system:data_stale 0   # clear

# Simulate agent halt
docker compose stop ta_agent        # TUI shows ta as HALTED within ~3s
docker compose start ta_agent       # recovers

# Test API offline fallback
docker compose stop dashboard_api   # metrics panel shows fallback message
```
