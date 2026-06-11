# Operator Commands — Terminal Cheatsheet

How to start, stop, watch, and reset the PolyScalper AI stack from a terminal.

The fastest interface is the `p*` alias family in `~/.zshrc` (each `cd`s to the
repo first, so they work from anywhere). The underlying command is listed next to
each alias so you can run it directly if the alias isn't loaded.

## Start / stop

| Alias | Runs | Does |
|---|---|---|
| `pstart` | `./scripts/start.sh` | Boot the full stack: Docker (6 PM agents + redis + dashboard_api) → wait for heartbeats → start HL agent → launch TUI |
| `pstop` | `./scripts/start.sh --stop` | Stop HL agent, reset HL kill-switch + circuit breaker, `docker compose down` |
| `pbuild` | `./scripts/start.sh --build` | Same as `pstart` but force a Docker image rebuild |
| `pps` | `docker compose ps` | Container status |
| `pcd` | `cd $POLYSCALPER_ROOT` | Jump to the repo root |

Re-running `pstart` while the stack is already up is safe: it detects running
containers, ensures the HL agent is alive, and re-attaches the TUI. That's the
**"reconnect to the dashboard"** command after the dashboard window closes.

### `start.sh` flags (when calling the script directly)

| Flag | Effect |
|---|---|
| `--no-tui` | Start everything but skip the dashboard — system keeps running in the background |
| `--stop` | Stop all services (also clears latched HL halt state) |
| `--build` | Force a Docker image rebuild |
| `--logs <agent>` | Follow one container's logs (e.g. `ta_agent`, `executor_agent`) |
| `--tutorial` / `--no-tutorial` | Force-show / skip the first-run tutorial |

## Dashboard & logs

| Alias | Runs | Does |
|---|---|---|
| `ptui` | `python3 scripts/tui_dashboard.py` | Re-launch the terminal dashboard (what `pstart` opens at the end) |
| `plogs` | `docker compose logs -f` | Stream all container logs |
| `plogs-hl` | `tail -f logs/hl_agent.log` | Follow the Hyperliquid agent (host process, not a container) |
| — | `./scripts/start.sh --logs <agent>` | Follow one PM agent's container logs |

Dashboard API: **http://localhost:8000** when the stack is up.

**TUI key bindings:** `q` quit (containers keep running) · `l` stream an agent's
logs · `r` force refresh · `t` show tutorial.

## Monitoring (decision-flow watchers)

| Alias | Runs | Does |
|---|---|---|
| `pmonitor` | `monitor_pipeline.py` | Live decision flow: Data → TA → Risk → Executor → Trade Log, with anomaly flags (burst, stale, no_trades, lifecycle_stuck) |
| `pmonitor-paper` | `monitor_paper_trades.py` | Per-cycle paper-trade trail: signal → risk → entry → settlement (PnL, exit reason) |

Both are continuous pollers — Ctrl+C to stop.

## Hyperliquid controls

| Alias / command | Does |
|---|---|
| `phl-pipeline` | `run_hl.py --pipeline-only` — keep `hl:features:*` fresh **without trading**; quiet terminal between sessions |
| `phl-reset` | `reset_hl_trading_halt.py` — clear `hl:kill_switch` + circuit breaker (un-latch a halt). `pstop` runs this automatically |
| `phl` | `run_hl.py` — run the full HL stack **standalone in the foreground**. Do NOT run while `pstart`'s background HL agent is alive (two executors on one Redis = double trades) |
| `python scripts/clean_hl_paper_state.py` | Wipe HL paper state + `hl_fills` rows. **Dry-run by default** — `--yes` to mutate; `--redis-only` / `--sqlite-only` to scope |

`run_hl.py` also accepts `--testnet`, `--symbols BTC ETH`, `--config <path>`, `--capital <usd>`.

## Reset / cleanup

| Command | Does |
|---|---|
| `python scripts/reset_hl_trading_halt.py` | Clear HL kill-switch + circuit breaker (alias: `phl-reset`) |
| `python scripts/reset_paper_risk.py --yes` | Delete all `trade:log:*` keys — clears PM drawdown / daily-loss / consecutive-loss breakers |
| `python scripts/clean_hl_paper_state.py --yes` | Wipe HL paper Redis state + `hl_fills` rows |

## Tests

| Alias / command | Does |
|---|---|
| `ptest` / `make test` | Fast suite (unit + integration, no slow e2e) |
| `ptest-unit` / `make test-unit` | Unit only — fastest, for active dev |
| `ptest-int` / `make test-integration` | Integration only |
| `make test-hl` | HL-only subset |
| `make test-slow` | PM e2e (sims, docker, heartbeats) — run before merge |
| `make lint` | Fast ruff syntax/import check (~1s) |

Always use the `make` / `ptest` wrappers, never raw `pytest` — they set `PYTHONPATH=src`.

## Known gotchas

- **Dashboard RUNNING/STOPPED badge** reads the UI-only key `system:bot_state`,
  which `start.sh` doesn't set. If it shows STOPPED while the system is clearly up:
  `redis-cli set system:bot_state running`.
- **`phl` vs `pstart`'s HL agent** — `pstart` already launches the HL agent as a
  background daemon. Only use `phl` (standalone foreground) when that background
  agent is *not* running, or you'll have two executors writing the same Redis state.
