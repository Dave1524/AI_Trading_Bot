#!/usr/bin/env bash
# Hyperliquid — Paper Trading Entry Point (non-Docker)
# Usage:
#   ./scripts/start_hl.sh [--config PATH] [--capital USD] [--symbols BTC ETH]
#   ./scripts/start_hl.sh --stop
#
# This script:
#   - Resolves the Python interpreter
#   - Verifies Redis connectivity using the project RedisConfig/RedisClient
#   - Starts scripts/run_hl.py in the background (paper mode, testnet by default)
#   - Manages a PID file at .hl/hl_agent.pid for start/stop

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
# shellcheck source=include/polyscalper_hl_stack.inc.sh
source "$SCRIPT_DIR/include/polyscalper_hl_stack.inc.sh"

PID_DIR="$PROJECT_ROOT/.hl"
PID_FILE="$PID_DIR/hl_agent.pid"
LOG_DIR="$PROJECT_ROOT/logs"
LOG_FILE="$LOG_DIR/hl_agent.log"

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
# Python resolution (prefer project venv)
# ──────────────────────────────────────────────────
if [[ -f "$PROJECT_ROOT/.venv/bin/python" ]]; then
  PYTHON="$PROJECT_ROOT/.venv/bin/python"
elif command -v python3 &>/dev/null; then
  PYTHON="python3"
elif command -v python &>/dev/null; then
  PYTHON="python"
else
  err "No python interpreter found. Install Python 3.10+ or activate your venv."
  exit 1
fi

# ──────────────────────────────────────────────────
# Argument parsing
# ──────────────────────────────────────────────────
ACTION="start"        # start | stop
CONFIG_PATH="config/hyperliquid.yaml"
CAPITAL_USD="10000"
SYMBOLS=()

print_help() {
  cat <<EOF
Usage:
  $0 [--config PATH] [--capital USD] [--symbols BTC ETH]
  $0 --stop

Examples:
  $0
      Start HL paper trading on default symbols from config/hyperliquid.yaml (testnet).

  $0 --symbols BTC ETH
      Override symbols to BTC and ETH.

  $0 --config config/hyperliquid.yaml --capital 20000
      Start with explicit config path and 20k USD capital.

  $0 --stop
      Stop the running HL trading agent (if any).

  HL stack (decomposed vs monolith):
      ./scripts/hl-stack show
      ./scripts/hl-stack set decomposed
      ./scripts/hl-stack set monolith
      Or: POLYSCALPER_HL_STACK=monolith $0
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --stop)
      ACTION="stop"
      shift
      ;;
    --config)
      shift
      CONFIG_PATH="${1:-}"
      if [[ -z "$CONFIG_PATH" ]]; then
        err "--config requires a path argument"
        exit 1
      fi
      shift
      ;;
    --capital)
      shift
      CAPITAL_USD="${1:-}"
      if [[ -z "$CAPITAL_USD" ]]; then
        err "--capital requires a numeric USD value"
        exit 1
      fi
      shift
      ;;
    --symbols)
      shift
      # Collect all subsequent non-flag arguments as symbols
      while [[ $# -gt 0 && "$1" != --* ]]; do
        SYMBOLS+=("$1")
        shift
      done
      ;;
    -h|--help)
      print_help
      exit 0
      ;;
    *)
      err "Unknown flag: $1"
      print_help
      exit 1
      ;;
  esac
done

# ──────────────────────────────────────────────────
# Helper: check if PID is running
# ──────────────────────────────────────────────────
is_pid_running() {
  local pid="$1"
  if [[ -z "$pid" ]]; then
    return 1
  fi
  if kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  return 1
}

# ──────────────────────────────────────────────────
# STOP path
# ──────────────────────────────────────────────────
if [[ "$ACTION" == "stop" ]]; then
  echo -e "\n${BOLD}Stopping Hyperliquid trading agent...${RESET}\n"

  if [[ ! -f "$PID_FILE" ]]; then
    warn "No PID file found at $PID_FILE — nothing to stop."
    exit 0
  fi

  PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if ! is_pid_running "$PID"; then
    warn "PID $PID is not running — cleaning up stale PID file."
    rm -f "$PID_FILE"
    exit 0
  fi

  info "Sending SIGTERM to PID $PID"
  kill "$PID" 2>/dev/null || true

  # Wait up to 10s for graceful shutdown
  for _ in {1..10}; do
    if ! is_pid_running "$PID"; then
      ok "HL trading agent stopped."
      rm -f "$PID_FILE"
      exit 0
    fi
    sleep 1
  done

  warn "PID $PID is still running after 10s. You may need to stop it manually."
  exit 1
fi

# ──────────────────────────────────────────────────
# START path — pre-flight checks
# ──────────────────────────────────────────────────
echo ""
echo -e "${BOLD}[1/3] Checking prerequisites...${RESET}"

cd "$PROJECT_ROOT"

# Config file
if [[ ! -f "$CONFIG_PATH" ]]; then
  err "Config file not found at $CONFIG_PATH"
  exit 1
fi
ok "Config file: $CONFIG_PATH"

# Redis connectivity (uses project RedisConfig/RedisClient)
info "Verifying Redis connectivity..."
if ! "$PYTHON" - <<'PY'
import sys

try:
    from config.schema import RedisConfig
    from redis_layer.client import RedisClient
except Exception as exc:  # pragma: no cover - defensive
    print(f"ERROR: failed to import Redis client: {exc}", file=sys.stderr)
    sys.exit(1)

try:
    client = RedisClient(RedisConfig())
    client.connect()
    if not client.ping():
        print("ERROR: Redis ping failed", file=sys.stderr)
        sys.exit(1)
except Exception as exc:
    print(f"ERROR: Redis connection failed: {exc}", file=sys.stderr)
    sys.exit(1)
PY
then
  err "Redis check failed — ensure Redis is running and config.schema.RedisConfig points to it."
  exit 1
fi
ok "Redis reachable via RedisConfig"

# Existing HL agent instance?
mkdir -p "$PID_DIR" "$LOG_DIR"
if [[ -f "$PID_FILE" ]]; then
  EXISTING_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
  if is_pid_running "$EXISTING_PID"; then
    warn "HL trading agent already running with PID $EXISTING_PID (PID file: $PID_FILE)"
    info "Logs: $LOG_FILE"
    exit 0
  else
    warn "Found stale PID file at $PID_FILE — removing."
    rm -f "$PID_FILE"
  fi
fi

echo ""
echo -e "${BOLD}[2/3] Starting Hyperliquid trading agent (paper mode)...${RESET}"

# Build symbol arguments for run_hl.py
RUN_ARGS=()
RUN_ARGS+=("--testnet")
RUN_ARGS+=("--config" "$CONFIG_PATH")
RUN_ARGS+=("--capital" "$CAPITAL_USD")
if [[ "${#SYMBOLS[@]}" -gt 0 ]]; then
  RUN_ARGS+=("--symbols")
  for sym in "${SYMBOLS[@]}"; do
    RUN_ARGS+=("$sym")
  done
fi

HL_EXTRA_FLAG=""
HL_EXTRA_FLAG="$(polyscalper_hl_stack_run_extra_args)" || exit 1
[[ -n "$HL_EXTRA_FLAG" ]] && RUN_ARGS+=("$HL_EXTRA_FLAG")

info "HL stack mode: $(polyscalper_hl_stack_mode_resolve)"
info "Command: $PYTHON scripts/run_hl.py ${RUN_ARGS[*]}"
info "Logs:    $LOG_FILE"

set +e
env PYTHONPATH="src" "$PYTHON" "$SCRIPT_DIR/run_hl.py" "${RUN_ARGS[@]}" >>"$LOG_FILE" 2>&1 &
HL_PID=$!
set -e

echo "$HL_PID" > "$PID_FILE"
ok "HL trading agent started with PID $HL_PID"

echo ""
echo -e "${BOLD}[3/3] Startup complete.${RESET}"
info "Mode:    PAPER (live trading not implemented)"
info "Config:  $CONFIG_PATH"
if [[ "${#SYMBOLS[@]}" -gt 0 ]]; then
  info "Symbols: ${SYMBOLS[*]}"
else
  info "Symbols: from HLConfig symbols list"
fi
info "To stop: ./scripts/start_hl.sh --stop"

