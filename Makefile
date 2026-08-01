.PHONY: test test-unit test-integration test-e2e test-slow test-all test-scenarios test-phase5-uat test-hl test-hl-net coverage lint lint-fix typecheck clean run-local start tui logs migrate preflight start-brief new-worktree

# Prefer venv python when present (pyproject.toml sets pythonpath)
PYTHON := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

# Default: fast (unit + integration, parallel, no slow e2e)
test:
	TZ=UTC $(PYTHON) -m pytest tests/unit/ tests/integration/ -n auto -q -m "not slow"

# Unit tests only — fastest, use during active development
test-unit:
	TZ=UTC $(PYTHON) -m pytest tests/unit/ -n auto -q

# Integration tests only
test-integration:
	TZ=UTC $(PYTHON) -m pytest tests/integration/ -n auto -q

# E2E suite — a CI gate since 2026-08-01. Runs serial in ~6s; the docker and
# canary tests skip themselves when the infrastructure is absent, so no marker
# filter is needed. Until this target existed, tests/e2e/ was collected by NO
# gate (not `test`, not `test-hl`, not `test-slow` — the scenario files carry no
# `slow` marker), and sat red with 6 failures for weeks. Audit 2026-08-01.
test-e2e:
	TZ=UTC $(PYTHON) -m pytest tests/e2e/ -q

# The `slow`-marked subset of e2e only. `test-e2e` supersedes this for gating;
# kept for the targeted "just the long simulations" run.
test-slow:
	$(PYTHON) -m pytest tests/e2e/ -v -m "slow"

# Full suite — CI only
test-all:
	TZ=UTC $(PYTHON) -m pytest tests/ -n auto -q

# Scenario suite — operator+market scenario tests from the scenario-factory workflow
# (tests/e2e + tests/integration so HL scenario tests run alongside PM/shared ones)
test-scenarios:
	$(PYTHON) -m pytest tests -k scenario -v

# HL gate: the whole unit suite. The former -k "test_hl" filter deselected 1695
# tests — the backtest harness, exit engine, HTF work and strategies all live in
# files without the prefix — and bought nothing back, since this runs in ~6s.
test-hl:
	TZ=UTC PYTHONPATH=src $(PYTHON) -m pytest tests/unit/ -n auto -q -m "not hl_net"

# HL sprint: tests requiring real testnet/mainnet access — never run in CI
test-hl-net:
	PYTHONPATH=src $(PYTHON) -m pytest tests/ -m "hl_net" -v

# Phase 5 UAT: Backtester & Executor (DOC-018, DOC-006 §4 Phase 5)
test-phase5-uat:
	$(PYTHON) -m pytest -n auto \
		tests/e2e/test_full_pipeline.py \
		tests/e2e/test_paper_trading.py \
		tests/e2e/test_monte_carlo.py \
		tests/e2e/test_reliability.py \
		tests/unit/test_clob_adapter.py \
		tests/unit/test_executor_consumption_rule.py \
		tests/unit/test_executor_fusion.py \
		tests/unit/test_executor_trade_log_writer.py \
		tests/unit/test_executor_slippage.py \
		tests/integration/test_learner_agent.py \
		-v

coverage:
	$(PYTHON) -m pytest tests/ --cov=src --cov-report=term-missing --cov-fail-under=80

# Fast lint — catches undefined names, syntax errors, import issues (~1s)
lint:
	$(PYTHON) -m ruff check src/ tests/ --no-fix -q

# Lint with auto-fix
lint-fix:
	$(PYTHON) -m ruff check src/ tests/ --fix

# Frontend TS type-check (Snag #39) — `tsc -b` type-checks the dashboard AND its
# .test.ts files, which vitest/esbuild skip. Run this before Docker's dashboard-build
# so a test-file type error fails here (~2s) instead of at agent-image build. Kept
# OUT of `make lint` on purpose: lint stays fast + Python-only so node-less worktrees
# can run it. Fails loudly if the frontend deps are missing rather than silently
# skipping (a silent skip is the exact bug this gate closes).
typecheck:
	@test -d node_modules || { echo "make typecheck: node_modules missing — run 'npm ci' first" >&2; exit 1; }
	npm run typecheck

# Preflight — verify env before starting work
preflight:
	@bash scripts/preflight.sh

# Branch setup for a brief-backed implement run (agent-neutral) — see DOC-011.
# Usage: make start-brief slug=<slug>   (add MODE=--inline for the quick-fix tier)
start-brief:
	@bash scripts/start_brief.sh $(slug) $(MODE)

# Worktree bootstrap with the four repo gotchas pre-handled — see DOC-011.
# Usage: make new-worktree slug=<slug>
new-worktree:
	@bash scripts/new_worktree.sh $(slug)

# Run all agents locally (requires Redis + venv + .env). Ctrl+C to stop.
run-local:
	TZ=UTC ./scripts/run_all_agents.sh

start:
	TZ=UTC ./scripts/start.sh

tui:
	TZ=UTC PYTHONPATH=src $(PYTHON) scripts/tui_dashboard.py

logs:
	@echo "=== Agent Logs ==="
	@ls -la /var/log/polyscalper/*.log 2>/dev/null || echo "No log files found. Use Docker or supervisord."

migrate:
	$(PYTHON) -c "from config.loader import load_config; from redis_layer.client import RedisClient; from redis_layer.operations import RedisOperations; from storage.database import DatabaseManager; from storage.migration import migrate_redis_trades_to_sqlite; c = load_config(); r = RedisClient(c.redis); r.connect(); db = DatabaseManager(c.storage.sqlite_path); db.initialize(); n = migrate_redis_trades_to_sqlite(RedisOperations(r), db); print(f'Migrated {n} trades')"

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null; true
	rm -rf .pytest_cache htmlcov .coverage
