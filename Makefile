.PHONY: test test-unit test-integration test-phase5-uat coverage lint clean run-local

# Prefer venv python when present (pyproject.toml sets pythonpath)
PYTHON := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

test:
	$(PYTHON) -m pytest tests/ -v

test-unit:
	$(PYTHON) -m pytest tests/unit/ -v

test-integration:
	$(PYTHON) -m pytest tests/integration/ -v

# Phase 5 UAT: Backtester & Executor (DOC-018, DOC-006 §4 Phase 5)
test-phase5-uat:
	$(PYTHON) -m pytest \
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

# Run all agents locally (requires Redis + venv + .env). Ctrl+C to stop.
run-local:
	./scripts/run_all_agents.sh

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null; true
	rm -rf .pytest_cache htmlcov .coverage
