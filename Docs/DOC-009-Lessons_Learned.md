# PolyScalper AI — Lessons Learned

**Purpose:** Compound learning across spec implementations so each new spec needs less context, fewer tokens, and produces higher-quality output. **Read at session start** (with CLAUDE.md, DOC-004 Development Plan, DOC-010 Snag List). **Update at session end** (after tests pass).

---

## How to Use

- **Start of session:** Read this doc to apply prior learnings and avoid repeating mistakes.
- **End of session:** After tests pass, add an entry for the spec you just completed. Focus on: what to reuse, what to avoid, and concrete tips for the *next* spec.

### Entry Template (copy per spec)

```markdown
### SPEC-XXX — [Spec short name]

| Aspect | Notes |
|--------|--------|
| **What worked** | Patterns, file layout, or context that sped things up or improved quality |
| **Avoid next time** | Pitfalls, wrong assumptions, or rework that could be skipped |
| **Context/tokens** | What to read first, what to skip, or how to shrink prompts |
| **For next spec** | 1–3 bullets the next implementer should know (contracts, order, tests, naming) |
```

---

## Entries

### SPEC-000 — Architecture foundation

| Aspect | Notes |
|--------|--------|
| **What worked** | Implementing contracts first (SPEC-000) gave every later spec a single import source; fakeredis + conftest fixtures avoided real Redis in unit tests |
| **Avoid next time** | Don’t create a top-level package named `redis` — use `redis_layer` (or similar) to avoid pip collision |
| **Context/tokens** | Reading §1 Contracts Registry + `src/contracts/__init__.py` before coding kept data shapes consistent; skip full PRD for routine implementation |
| **For next spec** | Always extend `BaseAgent` from `agents.base`; use absolute imports with `PYTHONPATH=src`; run `make test` not raw pytest |

### SPEC-001 — Data acquisition pipeline

| Aspect | Notes |
|--------|--------|
| **What worked** | Reusing `redis_layer` key helpers and contracts kept Redis keys consistent; PipelineAgent followed BaseAgent lifecycle and heartbeat pattern |
| **Avoid next time** | Don’t guess Gamma API query params — confirm `condition_ids`/`market_ids` format against live API when adding options |
| **Context/tokens** | DOC-004 Development_Plan §4 (Shared Infrastructure) listed existing modules; checking it first avoided re-implementing config/Redis |
| **For next spec** | `system:data_stale` is the single source of truth for “halt trading”; any agent that can declare data stale must set it |

### SPEC-007 — OpenRouter integration

| Aspect | Notes |
|--------|--------|
| **What worked** | Layered design (client, routing, spend_tracker, wrapper) kept concerns separate; mock requests.post in tests avoided real API calls |
| **Avoid next time** | Do not put API key in config — read from env only; spec says fail fast on first call if missing |
| **Context/tokens** | Config schema already had LLMConfig; extend it with task_type_to_model, openrouter_base_url, backoff params |
| **For next spec** | Callers (TA, Narrative, Learner) use OpenRouterWrapper.complete(task_type, messages); on from_fallback=True set LLM weight 0 |

### Phase 1 UAT — Foundation & Data (gate review)

| Aspect | Notes |
|--------|--------|
| **What worked** | Running full test suite (`make test` / `python -m pytest tests/ -v`) covered all 6 UAT scenarios; runbook + testing log gave clear pass/fail record; no DOC-010 Snag_List updates needed when all pass |
| **Avoid next time** | Ensure venv exists before UAT (e.g. `python3 -m venv .venv` and install deps); system Python may be externally managed and block pip install |
| **Context/tokens** | Phase 1 UAT maps 1:1 to DOC-004 Development_Plan §3 gate checks (config, data_pipeline, latency, openrouter, heartbeat, stale); use Testing_Strategy §4 Phase 1 table as checklist |
| **For next phase** | After every UAT run: (1) Record outcomes in DOC-012 Phase1-UAT-Log (or Phase N log); (2) Add failures to DOC-010 Snag_List; (3) Add DOC-009 Lessons_Learned entry for the gate |

*(Add new entries below this line after each spec session.)*
