# Phase 1 UAT Runbook — Foundation & Data

**Gate:** Data pipeline and config available for cost model and playbook.  
**Specs:** SPEC-000, SPEC-001, SPEC-007.  
**Reference:** [DOC-006-Testing_Strategy.md](../DOC-006-Testing_Strategy.md) §4 Phase 1.

---

## Prerequisites

- Redis running (or use fakeredis in automated tests).
- Environment: `PYTHONPATH=src` when running Python; optional `.env` for OpenRouter API key if testing live.
- For manual runs: config at `config/defaults.yaml`; env overrides per `.env.example`.

---

## UAT Scenarios

### UAT-P1-1 — Config load with defaults and override

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-000 AC-04, FR-06; perf bar (config load < 100ms) |
| **Preconditions** | Project root; `config/defaults.yaml` present. |
| **Steps** | 1. Run `python -m pytest tests/unit/test_config.py -v`. 2. Or: `python -c "from config.loader import load_config; c = load_config(); print(c.risk.stale_data_threshold)"` and override via env e.g. `STALE_DATA_THRESHOLD=45`. |
| **Expected outcome** | Config loads with canonical param names (e.g. `stale_data_threshold`, `max_position_pct`); override applied when set; load completes in < 100ms. |
| **Pass criteria** | All config unit tests pass; canonical names present; override visible in loaded config. |

---

### UAT-P1-2 — Data pipeline populates Redis keys within latency budget

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-001 AC-01, AC-02, NFR-01 (< 50ms) |
| **Preconditions** | Redis (or fakeredis) available; pipeline tests use mocks for Gamma/Binance. |
| **Steps** | 1. Run `python -m pytest tests/integration/test_data_pipeline.py tests/integration/test_data_pipeline_latency.py -v`. |
| **Expected outcome** | Keys `market:*`, `price:*` populated by pipeline; ingestion latency < 50ms where asserted. |
| **Pass criteria** | All data pipeline and latency integration tests pass. |

---

### UAT-P1-3 — OpenRouter call returns response; cost logged; daily cap tracked

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-007 AC-01, AC-05, FR-05 |
| **Preconditions** | OpenRouter API key in env for live test; or use mocks (default in pytest). |
| **Steps** | 1. Run `python -m pytest tests/integration/test_openrouter.py tests/unit/test_openrouter_wrapper.py tests/unit/test_openrouter_spend_tracker.py -v`. |
| **Expected outcome** | Completion returns response; cost logged; task-type routing correct; daily cap enforced. |
| **Pass criteria** | All OpenRouter unit and integration tests pass. |

---

### UAT-P1-4 — Data pipeline E2E: all keys and heartbeat

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-001 AC-03; SPEC-000 FR-05 |
| **Preconditions** | Redis (or fakeredis) available. |
| **Steps** | 1. Run `python -m pytest tests/integration/test_data_pipeline.py tests/e2e/test_heartbeat_pipeline.py -v`. |
| **Expected outcome** | Pipeline writes market, price, and heartbeat keys; `system:health:{pipeline_agent}` (or equivalent) present; no crash. |
| **Pass criteria** | All pipeline and heartbeat tests pass. |

---

### UAT-P1-5 — Data staleness triggers halt

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-001 AC-02; SPEC-000 failure table |
| **Preconditions** | Pipeline tests with staleness behavior. |
| **Steps** | 1. Run `python -m pytest tests/integration/test_data_pipeline.py -k stale -v`. |
| **Expected outcome** | When data > 30s old, pipeline sets halt (e.g. `system:data_stale`); trading would stop. |
| **Pass criteria** | Staleness-related tests pass. |

---

### UAT-P1-6 — OpenRouter timeout / daily cap returns fallback

| Element | Content |
|--------|---------|
| **Persona** | Operator / developer |
| **Traceability** | SPEC-007 AC-02, AC-04 |
| **Preconditions** | OpenRouter wrapper tests (mocked timeout or cap). |
| **Steps** | 1. Run `python -m pytest tests/unit/test_openrouter_wrapper.py tests/unit/test_openrouter_spend_tracker.py -v` (includes timeout and cap tests). |
| **Expected outcome** | On timeout (3s) or when daily cap reached: fallback result returned; caller not blocked; no extra spend at cap. |
| **Pass criteria** | Timeout and daily-cap tests pass. |

---

## Running full Phase 1 UAT (automated)

From project root with `PYTHONPATH` set via pyproject.toml:

```bash
make test
```

Or run only Phase 1–relevant tests:

```bash
python -m pytest tests/unit/test_config.py \
  tests/integration/test_data_pipeline.py \
  tests/integration/test_data_pipeline_latency.py \
  tests/integration/test_openrouter.py \
  tests/e2e/test_heartbeat_pipeline.py \
  tests/unit/test_openrouter_wrapper.py \
  tests/unit/test_openrouter_spend_tracker.py \
  -v
```

---

## Execution checklist (record in Testing Log)

Record each run in [DOC-012-Phase1-UAT-Log.md](DOC-012-Phase1-UAT-Log.md).

| Scenario ID | Pass? | Date | Tester | Notes |
|-------------|-------|------|--------|-------|
| UAT-P1-1 | | | | |
| UAT-P1-2 | | | | |
| UAT-P1-3 | | | | |
| UAT-P1-4 | | | | |
| UAT-P1-5 | | | | |
| UAT-P1-6 | | | | |

---

## After running UAT

1. **Testing log** — Record all scenario outcomes (pass/fail, date, tester, notes) in [DOC-012-Phase1-UAT-Log.md](DOC-012-Phase1-UAT-Log.md).
2. **Snag list** — Add any failures, blockers, or deviations to [../DOC-010-Snag_List.md](../DOC-010-Snag_List.md) (severity, spec, item, notes).
3. **Lessons learned** — Add a Phase 1 UAT entry to [../DOC-009-Lessons_Learned.md](../DOC-009-Lessons_Learned.md): what worked, what to avoid, tips for Phase 2+ UAT.
