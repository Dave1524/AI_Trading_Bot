#!/usr/bin/env bash
# Preflight check — run before starting a development session.
# Usage: make preflight  OR  bash scripts/preflight.sh
set -uo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

pass=0
warn=0
fail=0

check() {
  local label="$1" cmd="$2"
  if eval "$cmd" >/dev/null 2>&1; then
    echo -e "  ${GREEN}✓${NC} $label"
    pass=$((pass + 1))
  else
    echo -e "  ${RED}✗${NC} $label"
    fail=$((fail + 1))
  fi
}

check_warn() {
  local label="$1" cmd="$2"
  if eval "$cmd" >/dev/null 2>&1; then
    echo -e "  ${GREEN}✓${NC} $label"
    pass=$((pass + 1))
  else
    echo -e "  ${YELLOW}⚠${NC} $label (optional)"
    warn=$((warn + 1))
  fi
}

cd "$(dirname "$0")/.."

echo "Preflight check — $(date '+%Y-%m-%d %H:%M')"
echo ""

echo "Environment:"
check "Python venv active" "test -f .venv/bin/python"
check "pytest installed" ".venv/bin/python -m pytest --version"
check "ruff installed" ".venv/bin/python -m ruff --version"
check "PYTHONPATH=src imports work" ".venv/bin/python -c 'import sys; sys.path.insert(0,\"src\"); import domain; import contracts'"

echo ""
echo "Services:"
check_warn "Redis reachable" "redis-cli ping"
check_warn "API server (port 8000)" "curl -sf http://localhost:8000/api/health -o /dev/null"
check_warn "Docker running" "docker info"
check_warn "Frontend dev server (port 5173)" "curl -sf http://localhost:5173/ -o /dev/null"

echo ""
echo "Lint:"
ruff_output=$(.venv/bin/python -m ruff check src/ tests/ --no-fix -q 2>&1 | head -5)
if [ -z "$ruff_output" ]; then
  echo -e "  ${GREEN}✓${NC} ruff clean"
  pass=$((pass + 1))
else
  echo "$ruff_output"
  echo -e "  ${YELLOW}⚠${NC} ruff found issues (run: make lint-fix)"
  warn=$((warn + 1))
fi

echo ""
echo "---"
echo -e "Results: ${GREEN}${pass} passed${NC}, ${YELLOW}${warn} warnings${NC}, ${RED}${fail} failed${NC}"

if [ "$fail" -gt 0 ]; then
  echo -e "${RED}Fix failures before starting work.${NC}"
  exit 1
fi
