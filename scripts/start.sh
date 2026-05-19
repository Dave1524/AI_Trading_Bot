#!/usr/bin/env bash
# PolyScalper AI — Main entry point
# Usage: ./scripts/start.sh [--tutorial] [--no-tutorial] [--no-tui] [--stop] [--logs <agent>]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
TUTORIAL_MARKER="$PROJECT_ROOT/.tutorial_seen"
# shellcheck source=include/polyscalper_hl_stack.inc.sh
source "$SCRIPT_DIR/include/polyscalper_hl_stack.inc.sh"

# Resolve Python: prefer project venv, then python3, then python
if [[ -f "$PROJECT_ROOT/.venv/bin/python" ]]; then
  PYTHON="$PROJECT_ROOT/.venv/bin/python"
elif command -v python3 &>/dev/null; then
  PYTHON="python3"
elif command -v python &>/dev/null; then
  PYTHON="python"
else
  echo "ERROR: No python interpreter found. Install Python 3.10+ or activate your venv." >&2
  exit 1
fi

# ──────────────────────────────────────────────────
# ANSI colours
# ──────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
DIM='\033[2m'
RESET='\033[0m'

ok()   { echo -e "  ${GREEN}✓${RESET} $*"; }
warn() { echo -e "  ${YELLOW}⚠${RESET}  $*"; }
err()  { echo -e "  ${RED}✗${RESET}  $*" >&2; }
info() { echo -e "  ${CYAN}▸${RESET} $*"; }

# ──────────────────────────────────────────────────
# Argument parsing
# ──────────────────────────────────────────────────
SHOW_TUTORIAL=auto   # auto | yes | no
LAUNCH_TUI=yes
DO_STOP=no
LOGS_AGENT=""
FORCE_BUILD=no

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tutorial)      SHOW_TUTORIAL=yes ;;
    --no-tutorial)   SHOW_TUTORIAL=no ;;
    --no-tui)        LAUNCH_TUI=no ;;
    --stop)          DO_STOP=yes ;;
    --build)         FORCE_BUILD=yes ;;
    --logs)          shift; LOGS_AGENT="${1:-}"; ;;
    -h|--help)
      echo "Usage: $0 [--tutorial] [--no-tutorial] [--no-tui] [--stop] [--build] [--logs <agent>]"
      echo ""
      echo "Hyperliquid stack (run_hl.py): default is unified/decomposed agents."
      echo "  ./scripts/hl-stack show|set decomposed|set monolith"
      echo "  Or: POLYSCALPER_HL_STACK=monolith $0"
      exit 0 ;;
    *) echo "Unknown flag: $1"; exit 1 ;;
  esac
  shift
done

# ──────────────────────────────────────────────────
# --stop shortcut
# ──────────────────────────────────────────────────
if [[ "$DO_STOP" == "yes" ]]; then
  echo -e "\n${BOLD}Stopping all PolyScalper AI services...${RESET}\n"
  cd "$PROJECT_ROOT"

  # Stop HL agent if running
  HL_PID_FILE="$PROJECT_ROOT/.hl/hl_agent.pid"
  if [[ -f "$HL_PID_FILE" ]]; then
    HL_PID="$(cat "$HL_PID_FILE" 2>/dev/null || true)"
    if [[ -n "$HL_PID" ]] && kill -0 "$HL_PID" 2>/dev/null; then
      info "Stopping Hyperliquid agent (PID $HL_PID)..."
      kill "$HL_PID" 2>/dev/null || true
      for _ in {1..10}; do
        kill -0 "$HL_PID" 2>/dev/null || break
        sleep 1
      done
      if kill -0 "$HL_PID" 2>/dev/null; then
        warn "HL agent PID $HL_PID did not exit — sending SIGKILL"
        kill -9 "$HL_PID" 2>/dev/null || true
      fi
      ok "Hyperliquid agent stopped"
    else
      info "HL PID file found but process not running — cleaning up"
    fi
    rm -f "$HL_PID_FILE"
  fi

  # Redis is still up — clear HL kill switch + circuit breaker so the next Pstart
  # does not show a latched circuit_breaker_tripped from the prior session.
  info "Resetting HL kill switch and circuit breaker in Redis..."
  set +e
  env PYTHONPATH="src" "$PYTHON" "$SCRIPT_DIR/reset_hl_trading_halt.py"
  _hl_halt_reset_st=$?
  set -e
  if [[ "$_hl_halt_reset_st" -eq 0 ]]; then
    ok "HL trading halt state cleared"
  else
    warn "HL halt reset failed (exit ${_hl_halt_reset_st}). When Redis is up, run: $PYTHON scripts/reset_hl_trading_halt.py"
  fi

  docker compose down
  echo -e "\n${GREEN}All services stopped.${RESET}\n"
  exit 0
fi

# ──────────────────────────────────────────────────
# --logs shortcut
# ──────────────────────────────────────────────────
if [[ -n "$LOGS_AGENT" ]]; then
  cd "$PROJECT_ROOT"
  exec docker compose logs -f "$LOGS_AGENT"
fi

# ──────────────────────────────────────────────────
# TUTORIAL
# ──────────────────────────────────────────────────
show_tutorial() {
  local pages=(
"${BOLD}${CYAN}╔══════════════════════════════════════════════════╗
║      PolyScalper AI — Welcome!  (1/5)           ║
╚══════════════════════════════════════════════════╝${RESET}

PolyScalper AI is an autonomous multi-agent trading system
that scalps ${BOLD}binary prediction markets${RESET} on Polymarket.

It operates in two modes:
  ${YELLOW}PAPER${RESET}  — simulated trades, no real money at risk
  ${RED}LIVE${RESET}   — real CLOB orders on Polymarket (requires 500+ paper trades first)

The system completes a full decision cycle every ${BOLD}5 minutes${RESET}:
  Market data → Technical Analysis → Risk check → Order (or skip)"

"${BOLD}${CYAN}╔══════════════════════════════════════════════════╗
║      The 6 Agents  (2/5)                        ║
╚══════════════════════════════════════════════════╝${RESET}

${BOLD}Critical Path${RESET} (sync, must complete in <500ms):
  ${GREEN}data_pipeline${RESET}  ▸ Fetches odds, liquidity, BTC price feed
  ${GREEN}ta${RESET}            ▸ Wyckoff patterns, signal generation
  ${GREEN}risk${RESET}          ▸ Position sizing, loss cap checks
  ${GREEN}executor${RESET}      ▸ Signal fusion, CLOB order execution

${BOLD}Async (non-critical):${RESET}
  ${CYAN}narrative${RESET}      ▸ LLM sentiment analysis (degrades gracefully)
  ${CYAN}learner${RESET}        ▸ Meta-learning, weight calibration"

"${BOLD}${CYAN}╔══════════════════════════════════════════════════╗
║      Reading the TUI  (3/5)                     ║
╚══════════════════════════════════════════════════╝${RESET}

The TUI has three panels:

${BOLD}AGENTS (top-left)${RESET}
  Shows each agent, its status, and heartbeat age.
  ${GREEN}RUNNING${RESET} = healthy  ${YELLOW}STARTING${RESET} = initialising  ${RED}HALTED${RESET} = problem

${BOLD}MARKET SIGNALS (top-right)${RESET}
  Active market IDs, predicted direction, probability,
  confidence score, and expected value (bps).
  Banner appears if data is stale and trading is halted.

${BOLD}TRADING METRICS (bottom)${RESET}
  24h win rate vs break-even, trade count, PnL, LLM spend."

"${BOLD}${CYAN}╔══════════════════════════════════════════════════╗
║      Safety Thresholds  (4/5)                   ║
╚══════════════════════════════════════════════════╝${RESET}

${RED}${BOLD}Hard stops — system halts automatically:${RESET}
  Daily loss cap         ${BOLD}3%${RESET} of capital
  Drawdown circuit breaker ${BOLD}5%${RESET} of capital
  Data stale timeout     ${BOLD}30 s${RESET} without fresh data

${YELLOW}Minimums before a trade is placed:${RESET}
  Confidence threshold   ≥ ${BOLD}0.58${RESET}
  Market liquidity       ≥ ${BOLD}\$5,000${RESET} within 2% of mid
  Max slippage           ≤ ${BOLD}1%${RESET}

${CYAN}LLM spend cap:${RESET} ${BOLD}\$1.00/day${RESET} — narrative agent degrades gracefully if hit."

"${BOLD}${CYAN}╔══════════════════════════════════════════════════╗
║      How to Stop  (5/5)                         ║
╚══════════════════════════════════════════════════╝${RESET}

${BOLD}In the TUI:${RESET}  press ${YELLOW}q${RESET} — exits the dashboard.
             Containers ${BOLD}keep running${RESET} in the background.

${BOLD}Key bindings:${RESET}
  ${CYAN}l${RESET}  → stream Docker logs for a specific agent
  ${CYAN}t${RESET}  → show this tutorial inline
  ${CYAN}r${RESET}  → force immediate refresh

${BOLD}To fully stop all containers:${RESET}
  ${YELLOW}./scripts/start.sh --stop${RESET}
  or  ${YELLOW}docker compose down${RESET}

${DIM}Happy trading! Remember: paper mode first. 🚀${RESET}"
  )

  for i in "${!pages[@]}"; do
    clear
    echo ""
    echo -e "${pages[$i]}"
    echo ""
    echo -e "${DIM}── Page $((i+1))/${#pages[@]} ── press ${RESET}${BOLD}Enter${RESET}${DIM} to continue ──${RESET}"
    read -r
  done
  touch "$TUTORIAL_MARKER"
  clear
}

# Decide whether to show tutorial
if [[ "$SHOW_TUTORIAL" == "yes" ]]; then
  show_tutorial
elif [[ "$SHOW_TUTORIAL" == "auto" && ! -f "$TUTORIAL_MARKER" ]]; then
  show_tutorial
fi

# ──────────────────────────────────────────────────
# PRE-FLIGHT CHECKS
# ──────────────────────────────────────────────────
echo ""
echo -e "${BOLD}[1/5] Checking prerequisites...${RESET}"

# 1. Docker daemon
if ! docker info &>/dev/null; then
  err "Docker daemon is not running. Start Docker Desktop (or 'sudo systemctl start docker') and retry."
  exit 1
fi
ok "Docker daemon is running"

# 2. docker-compose.yml
if [[ ! -f "$PROJECT_ROOT/docker-compose.yml" ]]; then
  err "docker-compose.yml not found in $PROJECT_ROOT"
  exit 1
fi
ok "docker-compose.yml found"

# 3. .env file
if [[ ! -f "$PROJECT_ROOT/.env" ]]; then
  warn ".env file not found — narrative agent will degrade gracefully (no LLM)"
else
  ok ".env file found"
  if ! grep -q "OPENROUTER_API_KEY" "$PROJECT_ROOT/.env" 2>/dev/null; then
    warn "OPENROUTER_API_KEY missing from .env — narrative agent will degrade gracefully"
  fi
fi

# ──────────────────────────────────────────────────
# CHECK IF ALREADY RUNNING
# ──────────────────────────────────────────────────
cd "$PROJECT_ROOT"

RUNNING_COUNT=$(docker compose ps --filter "status=running" --quiet 2>/dev/null | wc -l | tr -d ' ')
if [[ "$RUNNING_COUNT" -gt 0 ]]; then
  ok "Containers already running ($RUNNING_COUNT services) — skipping Docker startup"

  # Still ensure HL agent is running
  HL_PID_FILE="$PROJECT_ROOT/.hl/hl_agent.pid"
  HL_RUNNING=no
  if [[ -f "$HL_PID_FILE" ]]; then
    EXISTING_HL_PID="$(cat "$HL_PID_FILE" 2>/dev/null || true)"
    if [[ -n "$EXISTING_HL_PID" ]] && kill -0 "$EXISTING_HL_PID" 2>/dev/null; then
      ok "Hyperliquid agent already running (PID $EXISTING_HL_PID)"
      HL_RUNNING=yes
    else
      rm -f "$HL_PID_FILE"
    fi
  fi
  if [[ "$HL_RUNNING" == "no" && -f "$PROJECT_ROOT/config/hyperliquid.yaml" ]]; then
    mkdir -p "$PROJECT_ROOT/.hl" "$PROJECT_ROOT/logs"
    HL_EXTRA_FLAG=""
    HL_EXTRA_FLAG="$(polyscalper_hl_stack_run_extra_args)" || exit 1
    HL_CMD=( "$SCRIPT_DIR/run_hl.py" --config "config/hyperliquid.yaml" --capital 10000 )
    [[ -n "$HL_EXTRA_FLAG" ]] && HL_CMD+=("$HL_EXTRA_FLAG")
    info "Hyperliquid stack mode: $(polyscalper_hl_stack_mode_resolve)"
    set +e
    env PYTHONPATH="src" "$PYTHON" "${HL_CMD[@]}" \
      >>"$PROJECT_ROOT/logs/hl_agent.log" 2>&1 &
    HL_PID=$!
    set -e
    echo "$HL_PID" > "$HL_PID_FILE"
    ok "Hyperliquid agent started (PID $HL_PID)"
  fi

  echo ""
  if [[ "$LAUNCH_TUI" == "yes" ]]; then
    echo -e "${BOLD}Launching terminal dashboard...${RESET}"
    exec "$PYTHON" "$SCRIPT_DIR/tui_dashboard.py"
  else
    info "Dashboard API:  http://localhost:8000"
    info "Run TUI:        $PYTHON scripts/tui_dashboard.py"
  fi
  exit 0
fi

# ──────────────────────────────────────────────────
# STARTUP SEQUENCE
# ──────────────────────────────────────────────────
echo ""
echo -e "${BOLD}[2/5] Starting Docker services...${RESET}"
# --build only when explicitly requested or when no image exists yet (first run)
IMAGE_EXISTS=$(docker images -q polyscalper 2>/dev/null || docker compose images -q 2>/dev/null | head -1)
if [[ "$FORCE_BUILD" == "yes" || -z "$IMAGE_EXISTS" ]]; then
  docker compose up -d --build 2>&1 | sed 's/^/      /'
else
  docker compose up -d 2>&1 | sed 's/^/      /'
fi

SERVICES=(redis data_pipeline ta_agent risk_agent executor_agent narrative_agent learner_agent dashboard_api)
TIMEOUT_CONTAINERS=60
START=$(date +%s)

echo ""
while true; do
  NOW=$(date +%s)
  ELAPSED=$(( NOW - START ))
  if [[ $ELAPSED -ge $TIMEOUT_CONTAINERS ]]; then
    err "Timed out waiting for containers to become healthy after ${TIMEOUT_CONTAINERS}s"
    docker compose ps
    exit 1
  fi

  ALL_UP=yes
  for svc in "${SERVICES[@]}"; do
    STATE=$(docker compose ps --format "{{.State}}" "$svc" 2>/dev/null || echo "missing")
    if [[ "$STATE" != "running" ]]; then
      ALL_UP=no
      break
    fi
  done

  if [[ "$ALL_UP" == "yes" ]]; then
    break
  fi
  sleep 1
done

for svc in "${SERVICES[@]}"; do
  STATE=$(docker compose ps --format "{{.State}}" "$svc" 2>/dev/null || echo "?")
  if [[ "$STATE" == "running" ]]; then
    ok "$svc  →  $STATE"
  else
    warn "$svc  →  $STATE"
  fi
done

# ──────────────────────────────────────────────────
# WAIT FOR AGENT HEARTBEATS
# ──────────────────────────────────────────────────
echo ""
echo -e "${BOLD}[3/5] Waiting for agents to report heartbeats...${RESET}"

AGENTS=(data_pipeline ta risk executor narrative learner)
TIMEOUT_AGENTS=30
START=$(date +%s)

while true; do
  NOW=$(date +%s)
  ELAPSED=$(( NOW - START ))
  if [[ $ELAPSED -ge $TIMEOUT_AGENTS ]]; then
    warn "Some agents have not reported heartbeats yet — launching TUI anyway"
    break
  fi

  ALL_HEALTHY=yes
  for agent in "${AGENTS[@]}"; do
    RESULT=$(docker compose exec -T redis redis-cli GET "system:health:${agent}" 2>/dev/null || echo "")
    if [[ -z "$RESULT" ]]; then
      ALL_HEALTHY=no
      break
    fi
  done

  if [[ "$ALL_HEALTHY" == "yes" ]]; then
    ok "All 6 agents healthy"
    break
  fi
  sleep 2
done

# ──────────────────────────────────────────────────
# START HYPERLIQUID AGENT
# ──────────────────────────────────────────────────
echo ""
echo -e "${BOLD}[4/5] Starting Hyperliquid agent...${RESET}"

HL_PID_DIR="$PROJECT_ROOT/.hl"
HL_PID_FILE="$HL_PID_DIR/hl_agent.pid"
HL_LOG_DIR="$PROJECT_ROOT/logs"
HL_LOG_FILE="$HL_LOG_DIR/hl_agent.log"
HL_CONFIG="config/hyperliquid.yaml"

mkdir -p "$HL_PID_DIR" "$HL_LOG_DIR"

HL_ALREADY_RUNNING=no
if [[ -f "$HL_PID_FILE" ]]; then
  EXISTING_HL_PID="$(cat "$HL_PID_FILE" 2>/dev/null || true)"
  if [[ -n "$EXISTING_HL_PID" ]] && kill -0 "$EXISTING_HL_PID" 2>/dev/null; then
    ok "Hyperliquid agent already running (PID $EXISTING_HL_PID)"
    HL_ALREADY_RUNNING=yes
  else
    rm -f "$HL_PID_FILE"
  fi
fi

if [[ "$HL_ALREADY_RUNNING" == "no" ]]; then
  if [[ -f "$PROJECT_ROOT/$HL_CONFIG" ]]; then
    HL_EXTRA_FLAG=""
    HL_EXTRA_FLAG="$(polyscalper_hl_stack_run_extra_args)" || exit 1
    HL_CMD=( "$SCRIPT_DIR/run_hl.py" --config "$HL_CONFIG" --capital 10000 )
    [[ -n "$HL_EXTRA_FLAG" ]] && HL_CMD+=("$HL_EXTRA_FLAG")
    info "Hyperliquid stack mode: $(polyscalper_hl_stack_mode_resolve)"
    set +e
    env PYTHONPATH="src" "$PYTHON" "${HL_CMD[@]}" \
      >>"$HL_LOG_FILE" 2>&1 &
    HL_PID=$!
    set -e
    echo "$HL_PID" > "$HL_PID_FILE"
    ok "Hyperliquid agent started (PID $HL_PID)"
    info "Logs: $HL_LOG_FILE"
  else
    warn "HL config not found at $HL_CONFIG — skipping Hyperliquid agent"
  fi
fi

# ──────────────────────────────────────────────────
# LAUNCH TUI
# ──────────────────────────────────────────────────
echo ""
if [[ "$LAUNCH_TUI" == "yes" ]]; then
  echo -e "${BOLD}[5/5] Launching terminal dashboard...${RESET}"
  echo ""
  exec "$PYTHON" "$SCRIPT_DIR/tui_dashboard.py"
else
  echo -e "${BOLD}[5/5] System running.${RESET}"
  info "Dashboard API:  http://localhost:8000"
  info "Run TUI:        $PYTHON scripts/tui_dashboard.py"
  info "View logs:      ./scripts/start.sh --logs <agent>"
  info "HL logs:        tail -f logs/hl_agent.log"
  info "Stop all:       ./scripts/start.sh --stop"
fi
