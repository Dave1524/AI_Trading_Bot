## PolyScalper / Hyperliquid — Startup Manual

This document describes how to start, stop, and monitor both the **Polymarket** and **Hyperliquid** tracks. It is intended as a living work instruction you can extend as the system evolves.

---

### 1. Prerequisites

- **OS**: macOS with Docker Desktop installed and running.
- **Python**: 3.10+ (preferably via a project virtualenv at `.venv/` in the repo root).
- **Repository**:
  - `cd /Users/davehamelink/dev/AI_Trading_Bot`
  - `git pull`
- **Environment**:
  - Optional `.env` file in the repo root (used mainly for OpenRouter API keys and related config). The system degrades gracefully if missing; LLM-based agents simply disable themselves.

---

### 2. Folder & Command Conventions

- **Project root**: `/Users/davehamelink/dev/AI_Trading_Bot`

Recommended shell aliases (add to your shell profile, e.g. `~/.zshrc`):

```bash
alias PCD='cd /Users/davehamelink/dev/AI_Trading_Bot'
alias Pstart='PCD && ./scripts/start.sh'
alias Pstop='PCD && ./scripts/start.sh --stop'

alias HCD='cd /Users/davehamelink/dev/AI_Trading_Bot'
alias Hstart='HCD && ./scripts/start_hl.sh'
alias Hstop='HCD && ./scripts/start_hl.sh --stop'
```

Key scripts:

- **Polymarket track**:
  - `scripts/start.sh` — main entry point (Docker stack + TUI).
- **Hyperliquid track**:
  - `scripts/start_hl.sh` — Hyperliquid trading agent (non-Docker orchestrator).
  - `scripts/run_hl.py` — low-level Hyperliquid entrypoint (called by `start_hl.sh`).

---

### 3. Polymarket Track — Start, Monitor, Stop

#### 3.1 Start Polymarket system

From the project root:

```bash
./scripts/start.sh
```

What this does:

- Resolves the Python interpreter (prefers `.venv/bin/python`, then `python3`, then `python`).
- Shows a 5-page **onboarding tutorial** on first run (can be skipped later).
- Pre-flight checks:
  - Verifies Docker daemon is running.
  - Verifies `docker-compose.yml` exists.
  - Warns if `.env` is missing or `OPENROUTER_API_KEY` is absent.
- Starts Docker services via `docker compose up -d`:
  - `redis`
  - `data_pipeline`
  - `ta_agent`
  - `risk_agent`
  - `executor_agent`
  - `narrative_agent`
  - `learner_agent`
  - `strategist_agent`
  - `dashboard_api`
- Waits for:
  - All services to enter the `running` state.
  - All **agent heartbeats** to appear in Redis (`system:health:{agent}`).
- Launches the **Polymarket TUI dashboard** (`scripts/tui_dashboard.py`).

Common options:

```bash
./scripts/start.sh --no-tutorial   # skip tutorial
./scripts/start.sh --no-tui        # start containers only, no TUI
./scripts/start.sh --logs executor # stream logs for a specific agent
```

#### 3.2 Use the Polymarket TUI

The TUI appears once containers are healthy.

- **Key bindings**:
  - `q` — quit the TUI; containers keep running.
  - `l` — open a prompt to stream Docker logs for a given agent.
  - `t` — show the tutorial pages inline.
  - `r` — force manual refresh.

- **Panels**:
  - **AGENTS (top-left)**:
    - Shows `data_pipeline`, `ta`, `risk`, `executor`, `narrative`, `learner`.
    - Status colour-coded: green (RUNNING), yellow (STARTING), red (HALTED/STOPPED).
  - **MARKET SIGNALS (top-right)**:
    - Active markets, TA direction, probabilities, confidence, expected value.
    - Banner if `system:data_stale = "1"` (trading halted due to stale data).
  - **TRADING METRICS (bottom)**:
    - 24h win rate vs break-even, trade count, net PnL, cost per trade, LLM spend.
  - **Footer**:
    - System mode (PAPER/LIVE), last updated time, and any global error messages.

Closing the TUI with `q` does **not** stop the containers; it only closes the dashboard.

#### 3.3 Stop Polymarket system

From the project root:

```bash
./scripts/start.sh --stop
```

This runs `docker compose down` and stops all PolyScalper containers (including Redis and the dashboard).

---

### 4. Hyperliquid Track — Start, Monitor, Stop

The Hyperliquid track runs as a **plain Python process** that uses the same Redis as the Polymarket stack. No Docker orchestration is required for HL at this stage.

#### 4.1 Start Hyperliquid trading agent (paper mode)

From the project root:

```bash
./scripts/start_hl.sh
```

Defaults:

- Uses `config/hyperliquid.yaml`.
- Uses `capital_usd = 10000`.
- Uses symbols from `HLConfig.symbols`.
- Forces **testnet** and **paper mode** (live mode not implemented).

Optional flags:

```bash
./scripts/start_hl.sh --config config/hyperliquid.yaml
./scripts/start_hl.sh --capital 20000
./scripts/start_hl.sh --symbols BTC ETH
```

Flags can be combined:

```bash
./scripts/start_hl.sh --config config/hyperliquid.yaml --capital 15000 --symbols BTC ETH
```

Script behaviour:

1. **Python resolution**
   - Prefers `PROJECT_ROOT/.venv/bin/python`, then `python3`, then `python`.

2. **Pre-flight checks**
   - Verifies the config file exists at the selected `--config` path.
   - Verifies **Redis connectivity** using:
     - `config.schema.RedisConfig`
     - `redis_layer.client.RedisClient.connect()` + `ping()`
   - Fails fast with a clear error if Redis is unreachable or import wiring is broken.

3. **Single-instance guard**
   - Uses `.hl/hl_agent.pid`:
     - If the PID exists and is running, reports it and exits (no duplicate instance).
     - If the PID file exists but the process is dead, removes the stale PID file.

4. **Start the agent**
   - Ensures:
     - PID directory: `.hl/`
     - Log directory: `logs/`
   - Starts:
     - `PYTHONPATH=src <python> scripts/run_hl.py --testnet --config ... --capital ... [--symbols ...]`
     - In the background, with stdout/stderr appended to `logs/hl_agent.log`.
   - Writes the new PID into `.hl/hl_agent.pid`.
   - Prints a summary:
     - PID
     - Config path
     - Symbols used (or “from HLConfig”)
     - Log file path
     - Reminder that mode is **PAPER** only.

#### 4.2 Monitor Hyperliquid behaviour

There is no dedicated HL TUI yet; monitoring is via:

- **Log file**:

  ```bash
  tail -f logs/hl_agent.log
  ```

- **Redis keys** (for debugging/metrics):
  - `hl:features:{symbol}:latest` — feature snapshots (JSON).
  - `hl:signals:{symbol}` — Redis Stream of strategy signals.
  - `hl:trade_log:{trade_id}` — per-trade hashes for paper fills.
  - `hl:monitoring:metrics` — aggregated metrics (fills_total, rejects_total, signals_total, etc.).
  - `hl:latency:{stage}` — per-stage latency samples.
  - `hl:kill_switch`, `hl:kill_switch:reason`, `hl:circuit_breaker:state` — HL risk and circuit-breaker state.

As the dashboard API and frontend integrate more HL views, these metrics will surface there as well.

#### 4.3 Stop Hyperliquid trading agent

From the project root:

```bash
./scripts/start_hl.sh --stop
```

What this does:

- Reads `.hl/hl_agent.pid`.
- If the PID is running:
  - Sends `SIGTERM` and waits up to 10 seconds for a clean shutdown.
  - Deletes the PID file if shutdown succeeds.
- If there is no PID file or it is stale:
  - Warns, and removes the stale PID file if present.

Manual fallback (if the process does not terminate cleanly):

```bash
cat .hl/hl_agent.pid   # see PID
kill -9 <PID>
rm -f .hl/hl_agent.pid
```

---

### 5. Running Both Tracks in Parallel

You can run Polymarket and Hyperliquid at the same time; they share Redis but use **separate key namespaces**.

#### 5.1 Start order

1. **Start Polymarket stack (includes Redis)**:

   ```bash
   ./scripts/start.sh        # or: Pstart
   ```

2. **Start Hyperliquid trading agent**:

   ```bash
   ./scripts/start_hl.sh     # or: Hstart
   ```

Keyspace separation:

- Hyperliquid: keys under `hl:*` (features, signals, trade logs, metrics, latency, risk).
- Polymarket: keys under `market:*`, `signal:*`, `risk:*`, etc.
- Shared safety flag: `system:data_stale` (both tracks respect this to halt trading on stale data).

#### 5.2 Stopping

- **Stop Hyperliquid only**:

  ```bash
  ./scripts/start_hl.sh --stop   # or: Hstop
  ```

- **Stop Polymarket (and Redis)**:

  ```bash
  ./scripts/start.sh --stop      # or: Pstop
  ```

If you intend to shut down Redis (via `Pstop`), stop HL first so the HL agent does not keep trying to talk to a dead Redis.

---

### 6. Common Workflows

#### 6.1 Polymarket-only development

- Start:

  ```bash
  PCD
  Pstart            # ./scripts/start.sh
  ```

- Use the TUI for status and metrics; exit with `q` when you just want containers to keep running.

- Stop:

  ```bash
  Pstop             # ./scripts/start.sh --stop
  ```

#### 6.2 Hyperliquid-only development

- Ensure a Redis instance is running and `RedisConfig` points to it (this could be Docker-based, or a standalone Redis).

- Start:

  ```bash
  HCD
  Hstart            # ./scripts/start_hl.sh [flags]
  ```

- Monitor via:
  - `tail -f logs/hl_agent.log`
  - Checking relevant `hl:*` Redis keys.

- Stop:

  ```bash
  Hstop
  ```

#### 6.3 Full pipeline check (Polymarket + HL)

1. Start Polymarket (`Pstart`), wait for TUI to show all agents green.
2. Confirm `system:data_stale` is not flagged.
3. Start HL (`Hstart`).
4. Tail `logs/hl_agent.log` to verify:
   - WebSockets connect.
   - Features and signals are being produced.
   - Paper trades are logged to `hl:trade_log:*`.
5. Close the Polymarket TUI with `q` if desired; all containers and the HL agent continue to run.
6. When finished:
   - `Hstop`
   - `Pstop`

---

### 7. Troubleshooting Notes

- **Docker not running (Polymarket)**:
  - `./scripts/start.sh` will error if the daemon is down.
  - Start Docker Desktop and retry.

- **Redis not reachable (Hyperliquid)**:
  - `./scripts/start_hl.sh` will fail at the Redis pre-flight step.
  - Ensure either:
    - Polymarket stack is up and providing Redis; or
    - A standalone Redis server is running, and `RedisConfig` is set accordingly.

- **HL PID file issues**:
  - If `start_hl.sh` reports an already-running agent but you suspect a crash:
    - Check with `ps aux | grep run_hl.py`.
    - If the process is gone, remove `.hl/hl_agent.pid` and start again.

- **Persistent `system:data_stale`**:
  - If the Polymarket TUI or HL logs indicate data is stale:
    - Investigate the data pipelines (Polymarket data pipeline or HL `MarketDataCollector`).
    - Once data is healthy, confirm that `system:data_stale` returns to `"0"` before resuming trading.

---

This manual is intentionally high-level and operational. As you add new components (e.g., an HL TUI, Docker-based HL services, extended UAT/phase gates), append new sections here with the exact commands and expected behaviour so this document remains the single source of truth for system startup and shutdown.

