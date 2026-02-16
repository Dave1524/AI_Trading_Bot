.PHONY: test test-unit test-integration coverage lint clean

test:
	python3 -m pytest tests/ -v

test-unit:
	python3 -m pytest tests/unit/ -v

test-integration:
	python3 -m pytest tests/integration/ -v

coverage:
	python3 -m pytest tests/ --cov=src --cov-report=term-missing --cov-fail-under=80

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null; true
	rm -rf .pytest_cache htmlcov .coverage
