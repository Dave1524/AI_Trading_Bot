.PHONY: test test-unit test-integration coverage lint clean

test:
	python -m pytest tests/ -v

test-unit:
	python -m pytest tests/unit/ -v

test-integration:
	python -m pytest tests/integration/ -v

coverage:
	python -m pytest tests/ --cov=src --cov-report=term-missing --cov-fail-under=80

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null; true
	rm -rf .pytest_cache htmlcov .coverage
