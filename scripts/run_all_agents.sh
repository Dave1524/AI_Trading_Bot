#!/usr/bin/env bash
# Run all PolyScalper agents locally from a single terminal.
# Requires: Redis running, venv created, .env present.
# Press Ctrl+C to stop all agents.

set -e
cd "$(dirname "$0")/.."

# Activate venv if present
if [[ -f .venv/bin/activate ]]; then
  source .venv/bin/activate
fi

# Ensure PYTHONPATH
export PYTHONPATH="${PYTHONPATH:-}:$(pwd)/src"

AGENTS=(data_pipeline ta risk executor narrative learner)
PIDS=()

cleanup() {
  echo ""
  echo "Stopping all agents..."
  for pid in "${PIDS[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
  echo "Done."
  exit 0
}

trap cleanup SIGINT SIGTERM

echo "Starting agents (Ctrl+C to stop all)..."
echo ""

# Start data_pipeline first
echo "  [1/6] data_pipeline"
AGENT=data_pipeline python scripts/run_agent.py &
PIDS+=($!)
sleep 2

# Start the rest
i=2
for agent in ta risk executor narrative learner; do
  echo "  [$i/6] $agent"
  AGENT=$agent python scripts/run_agent.py &
  PIDS+=($!)
  ((i++))
  sleep 0.5
done

echo ""
echo "All 6 agents running. Logs above. Ctrl+C to stop."
wait
