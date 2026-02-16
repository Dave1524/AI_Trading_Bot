# Contributing to PolyScalper AI

## Running Tests

- **Full suite:** `make test` (uses pyproject.toml pythonpath)
- **Unit:** `make test-unit`
- **Integration:** `make test-integration`
- **Coverage:** `make coverage`

Do **not** run raw `pytest` without `make` — PYTHONPATH must include `src`.

## Branch / PR Expectations

- Branch from `master`
- Ensure all tests pass before opening a PR
- Reference spec (SPEC-XXX) or doc (DOC-XXX) when adding features

## Key Directories

- `src/contracts/` — Shared data contracts (import, never redefine)
- `config/defaults.yaml` — Canonical config; use env overrides, not hardcoding
- `Docs/` — PRDs, specs, architecture
- `tests/conftest.py` — Shared fixtures (Redis mock, config)

## Conventions

- Import contracts from `src/contracts/`
- Use `redis_layer` (not `redis`) for Redis helpers
- Extend `BaseAgent` for new agents
- No secrets in repo; use `.env` and document in DOC-008
