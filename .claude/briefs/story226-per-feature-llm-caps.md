# Brief: Per-feature LLM cost caps (Story 226 / Sprint 2.5)
**Spec:** Notion Sprint 2.5 / Story 226 — AI Instrumentation Foundation  **Track:** Polymarket + shared  **Date:** 2026-06-04

> **Sprint context:** Sprint 2.5 has two stories implemented SEQUENTIALLY because they share core files (`spend_tracker.py`, `wrapper.py`, config, `keys.py`). **This story (226) lands FIRST.** Story 227 (per-call instrumentation + value attribution + experiment arms) builds ON 226 and must not start until 226 is merged. Both stories must leave the `NarrativeSignal` output schema and the Data→TA→Risk→Executor critical path untouched. Story 226 gates Sprint 3 (Story 233 NarrativeAgent RAG + tool use).

## Why
With a single global `$1/day` cap, a NarrativeAgent doing 3-turn tool-use loops over N markets hits the cap in minutes, then silently degrades to neutral for the rest of the session — Story 233 would *appear* shipped while doing nothing. Splitting the cap per feature isolates each consumer's budget so one greedy feature cannot starve the others.

## Acceptance criteria
Verbatim from the story (every bullet must be covered):
- `llm_daily_spend_cap_usd` (today a single float on `LLMConfig` in `src/config/schema.py`, set in the `defaults.yaml` `llm:` block) becomes a per-feature mapping `llm_daily_spend_caps: dict[str, float]` with keys: `narrative`, `regime_bias`, `attribution`, `filter`, `default`.
- Helper `budget_remaining(feature: str) -> float` on the spend tracker returns remaining budget for THAT feature only.
- Existing LLM call sites updated to declare which feature is spending (`narrative_agent` → `"narrative"`, `strategist`/regime → `"regime_bias"`, etc. — use the authoritative feature→task_type mapping from the code map).
- An unknown/unrecognised feature key falls back to the `"default"` budget (set `default` to `$1.00` to preserve current behaviour).
- Unit tests cover: budget isolation across features, daily reset at UTC midnight, fallback for an unknown feature.
- Document the new config schema in `Docs/DOC-008-Developer_Setup_Guide.md`.

**Explicitly NOT in scope:** per-symbol/per-strategy granularity; dynamic budget reallocation based on Sharpe (that is Story 227); spending dashboards.

**Effort:** S (~1 day).

> **Spec correction (trust the code map over the spec):** the Notion spec text cites `src/config/global.py` — **that file does not exist.** The real config lives in `src/config/schema.py` (the `LLMConfig` dataclass, line 73-82), `src/config/loader.py` (YAML→dataclass + env + validation), and `config/defaults.yaml` (the `llm:` block, line 48-61). Use these three.

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | The spend tracker owns per-feature accounting and remaining-budget math; the wrapper owns the cap *decision* at the call boundary; the config dataclass owns the *shape*. None reach into another's job. | `src/openrouter/spend_tracker.py`, `src/openrouter/wrapper.py`, `src/config/schema.py` |
| O — OCP | A new feature = a new key in `llm_daily_spend_caps` (config) + a new `task_type → feature` entry — no tracker/wrapper code change. The fallback-to-`default` rule mirrors `routing.get_model_for_task_type`'s lookup-with-fallback, so new task_types degrade gracefully. | `src/config/schema.py`, `src/openrouter/feature_map.py` (new) |
| L — LSP | `DailySpendTracker` keeps its existing methods (`get_daily_spend`, `is_at_cap`, `would_exceed_cap`, `add`) working — now feature-scoped via an optional `feature` arg defaulting to `"default"`, so any existing caller that passes no feature behaves exactly as before. `budget_remaining(feature)` is additive. | `src/openrouter/spend_tracker.py` |
| I — ISP | The wrapper depends only on the tracker's narrow per-feature methods; callers depend only on `wrapper.complete(task_type, ...)` and never see the cap mechanics. `budget_remaining` is a separate query method nobody on the critical path needs. | `src/openrouter/wrapper.py` |
| D — DIP | The wrapper resolves `task_type → feature` through one pure function (`feature_for_task_type`), not hardcoded literals; SDK/`requests` stays in `src/openrouter/`. Config flows in as `LLMConfig`, never read from disk by the tracker. | `src/openrouter/feature_map.py` (new), `src/openrouter/spend_tracker.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/config/schema.py` | schema | nothing (dataclasses) |
| `src/config/loader.py` | config loader | `schema.*` |
| `src/config/overrides.py` | config (strategist runtime overrides) | `schema.GlobalConfig` |
| `src/openrouter/feature_map.py` (new) | adapter (pure mapping) | nothing |
| `src/openrouter/spend_tracker.py` | adapter (in-memory accounting) | `LLMConfig` |
| `src/openrouter/routing.py` | adapter (pure mapping, model lookup — UNCHANGED, used as the precedent pattern) | `LLMConfig` |
| `src/openrouter/wrapper.py` | adapter facade | `OpenRouterClient`, `DailySpendTracker`, `feature_map`, `routing` |
| `src/strategist/guardrails.py` | strategist logic (immutable-param guard) | `decision_parser` |
| `src/narrative/sentiment.py`, `src/agents/strategist_agent.py` | callers (pass `task_type` only — unchanged at the call line) | `OpenRouterWrapper` |

## Key design decisions (resolving the open questions — see Pre-conditions for full rationale)
1. **The cap dict is keyed by the spec's FIVE feature names**, NOT by `task_type`. The spec mandates exactly `{narrative, regime_bias, attribution, filter, default}` as the dict keys, so honour them literally. A pure `task_type → feature` map (new `feature_map.py`) translates at the wrapper seam. This keeps the five existing `task_type` literals at the call sites untouched and avoids renaming `task_type_to_model`.
2. **Per-feature caps REPLACE the single global total** — there is no global aggregate cap on top. Each feature's spend is tracked and gated independently. (Spec phrasing "becomes a per-feature mapping" = replacement, not addition.)
3. **Unknown feature → `"default"` budget** (set to `$1.00`), mirroring `routing.get_model_for_task_type`'s fallback. An unrecognised `task_type` first maps to `"default"` feature, then reads the `default` cap.
4. **Tracking stays in-memory / per-process** (unchanged). No Redis-backed cross-process budget — that is a much larger change and is not required by the acceptance bullets (they only test isolation, reset, fallback in-process). Documented as a known limitation. NO new Redis key is added by this story.
5. **Env override for the cap is DROPPED** (a `dict[str, float]` has no clean single-float env representation; per-feature env suffixes are scope creep). The `POLYSCALPER_LLM_DAILY_SPEND_CAP_USD` env entry is removed from `_ENV_OVERRIDES`; the corresponding env test is removed/retargeted.
6. **Strategist stays unable to touch any cap.** The `guardrails.IMMUTABLE_PARAMS` exact-string `"llm.llm_daily_spend_cap_usd"` is replaced with the new field path `"llm.llm_daily_spend_caps"` AND the immutable check is widened to a prefix match so per-feature sub-paths (e.g. `llm.llm_daily_spend_caps.narrative`) are also blocked. `overrides.py` is NOT extended to support dict/3-part paths (out of scope — keeps strategist incapable of tuning caps, which is the safe default).
7. **The strategist `complete()` signature mismatch is OUT OF SCOPE** (pre-existing bug: `strategist_agent.py:87` passes `system_prompt=/user_prompt=` and expects a dict; the real `complete()` takes `messages=` and returns a 3-tuple). The strategist's wrapper defaults to `None` so the broken branch never executes. Do not fix here; flag for a separate task. The `regime_bias` feature mapping still applies to the `strategy_review`/`strategy_major_review` task_types it *would* use.

## Files to modify
- **`src/config/schema.py`** — replace `LLMConfig.llm_daily_spend_cap_usd: float = 1.00` (line 75) with `llm_daily_spend_caps: dict[str, float] = field(default_factory=_default_llm_daily_spend_caps)`. Add a module-level `_default_llm_daily_spend_caps()` factory (mirror `_default_task_type_to_model` at line 63) returning `{"narrative": 1.00, "regime_bias": 1.00, "attribution": 1.00, "filter": 1.00, "default": 1.00}`. (`field` is already imported.)
- **`src/config/loader.py`** —
  - Remove the env-override entry `"LLM_DAILY_SPEND_CAP_USD": ("llm", "llm_daily_spend_cap_usd", float)` at line 61 (decision #5).
  - Replace the validation block at lines 126-127 (`if config.llm.llm_daily_spend_cap_usd < 0:`) with a loop that iterates `config.llm.llm_daily_spend_caps.items()` and raises `ValueError` on any negative value, and raises if the required `"default"` key is missing. (Section build at line 177-179 needs no change — `cls(**section_data)` still works because `defaults.yaml` will carry the dict under `llm_daily_spend_caps`.)
- **`config/defaults.yaml`** — replace line 49 `llm_daily_spend_cap_usd: 1.00` with a nested mapping:
  ```yaml
  llm_daily_spend_caps:                # per-feature daily budgets (USD); unknown feature -> default
    narrative: 1.00
    regime_bias: 1.00
    attribution: 1.00
    filter: 1.00
    default: 1.00
  ```
- **`src/openrouter/spend_tracker.py`** — rework `DailySpendTracker` to track spend **per feature per UTC date**:
  - Change `_spend_by_date: dict[str, float]` to `_spend_by_date: dict[str, dict[str, float]]` (date → feature → usd).
  - `_ensure_date()` seeds an empty inner dict for the new date.
  - Add `_cap_for(feature: str) -> float`: `self._config.llm_daily_spend_caps.get(feature, self._config.llm_daily_spend_caps["default"])` (lookup-with-`default` fallback).
  - `get_daily_spend(feature: str = "default") -> float` — spend for that feature today.
  - `would_exceed_cap(additional_cost: float, feature: str = "default") -> bool` — `get_daily_spend(feature) + additional_cost > _cap_for(feature)`.
  - `is_at_cap(feature: str = "default") -> bool` — `get_daily_spend(feature) >= _cap_for(feature)`.
  - `add(cost_usd: float, feature: str = "default") -> None` — accumulate into the feature bucket; log line updated to include feature + its cap.
  - **NEW** `budget_remaining(feature: str) -> float` — `max(0.0, _cap_for(feature) - get_daily_spend(feature))`.
  - Keep all signatures backward-compatible via the `feature="default"` default arg (decision, LSP).
- **`src/openrouter/wrapper.py`** —
  - In `complete()` (line 38), at the top resolve `feature = feature_for_task_type(task_type)` (import from new `feature_map`).
  - Cap-check (line 52): `if self._spend_tracker.is_at_cap(feature):` → unchanged fallback `(None, 0.0, True)`.
  - Spend record (line 68): `self._spend_tracker.add(cost_usd, feature)`.
  - Log line (line 70-75): include `feature`.
- **`src/strategist/guardrails.py`** — replace `"llm.llm_daily_spend_cap_usd"` (line 13) in `IMMUTABLE_PARAMS` with `"llm.llm_daily_spend_caps"`, and change the immutable check in `validate_decisions` (line 49) from exact `in IMMUTABLE_PARAMS` to ALSO block any path that startswith an immutable path + `"."` (prefix match), so `llm.llm_daily_spend_caps.narrative` is rejected too. (Add a small helper `_is_immutable(path: str) -> bool` for clarity.)
- **`src/strategist/prompt_template.py`** — update rule #5 string (line 14) to say `llm_daily_spend_caps` instead of `llm_daily_spend_cap_usd` (documentation-only; keeps the prompt consistent with the new field name).
- **`tests/unit/test_openrouter_spend_tracker.py`** — rewrite all 5 tests for the dict shape + add the 3 acceptance tests (isolation, midnight reset, unknown→default). See Test plan.
- **`tests/unit/test_config.py`** — update `test_llm_defaults` (line 48) to assert `cfg.llm.llm_daily_spend_caps["default"] == 1.00` (and the five keys present). **Remove** `test_env_override_llm` (lines 112-115) since the env override is dropped (or retarget it to assert the dict is unaffected by the now-absent env var).
- **`tests/unit/test_openrouter_wrapper.py`** — update line 37 `config.llm.llm_daily_spend_cap_usd = 0.0` to `config.llm.llm_daily_spend_caps = {"narrative": 0.0, "regime_bias": 0.0, "attribution": 0.0, "filter": 0.0, "default": 0.0}` (so the `sentiment`→`narrative` cap path is blocked).
- **`tests/integration/test_openrouter.py`** — update line 57 `config.llm.llm_daily_spend_cap_usd = 0.0003` to set the same low value on the relevant feature(s) in `llm_daily_spend_caps` (the `sentiment` task_type → `narrative` feature).
- **`tests/unit/test_llm_cost_budget.py`** — update line 52 assertion to `config.llm.llm_daily_spend_caps["default"] == 1.00`. (The cost-projection arithmetic test at line 40-46 uses a literal `1.10`/`1.00` ceiling, not the field — leave it, but confirm it still passes; if it reads the field anywhere, point it at `["default"]`.)
- **`Docs/DOC-008-Developer_Setup_Guide.md`** — see Documentation updates.

## Files to create
- **`src/openrouter/feature_map.py`** — pure `task_type → feature` translation (one concept per file, mirrors `routing.py`'s shape):
  ```python
  """Map LLM task_type -> spend-budget feature name (Story 226).

  Features (spec): narrative, regime_bias, attribution, filter, default.
  Unknown task_type -> "default" (mirrors routing.get_model_for_task_type fallback).
  """

  _TASK_TYPE_TO_FEATURE: dict[str, str] = {
      "sentiment": "narrative",
      "strategy_review": "regime_bias",
      "strategy_major_review": "regime_bias",
      "regime_detection": "regime_bias",
      "reflection": "default",
  }


  def feature_for_task_type(task_type: str) -> str:
      """Return the spend-budget feature for a task_type; 'default' if unknown."""
      return _TASK_TYPE_TO_FEATURE.get(task_type, "default")
  ```
  Rationale for the map (from the authoritative live-caller evidence in the code map): `sentiment` is the narrative agent's only live call → `narrative`; `strategy_review`/`strategy_major_review` are the strategist's regime-governing calls → `regime_bias`; `regime_detection` (config key, no live caller) → `regime_bias` for forward-compat; `reflection` (no live caller) → `default`. `attribution` and `filter` have no task_type yet (future placeholders) — they exist only as cap keys.
- **`tests/unit/test_openrouter_feature_map.py`** — assert each known `task_type` maps to its feature and an unknown one maps to `"default"`.

## New interfaces
Real signatures (verified against source). Changed lines noted.
```python
# src/config/schema.py  (replaces line 75)
def _default_llm_daily_spend_caps() -> dict[str, float]:
    return {"narrative": 1.00, "regime_bias": 1.00,
            "attribution": 1.00, "filter": 1.00, "default": 1.00}

@dataclass
class LLMConfig:
    llm_daily_spend_caps: dict[str, float] = field(default_factory=_default_llm_daily_spend_caps)
    llm_timeout_sec: int = 3
    llm_fallback: str = "rule_based"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    alert_unreachable_min: int = 5
    backoff_base_sec: float = 1.0
    backoff_max_sec: float = 60.0
    task_type_to_model: dict[str, str] = field(default_factory=_default_task_type_to_model)

# src/openrouter/spend_tracker.py
class DailySpendTracker:
    def __init__(self, config: LLMConfig) -> None: ...
    def _cap_for(self, feature: str) -> float: ...          # caps.get(feature, caps["default"])
    def get_daily_spend(self, feature: str = "default") -> float: ...
    def would_exceed_cap(self, additional_cost: float, feature: str = "default") -> bool: ...
    def is_at_cap(self, feature: str = "default") -> bool: ...
    def add(self, cost_usd: float, feature: str = "default") -> None: ...
    def budget_remaining(self, feature: str) -> float: ...  # max(0.0, cap - spend) for THAT feature

# src/openrouter/wrapper.py  (complete() resolves feature internally; signature UNCHANGED)
def complete(self, task_type: str, messages: list[dict[str, Any]],
             max_tokens: int = 1024, temperature: float = 0.3
             ) -> tuple[str | None, float, bool]: ...

# src/openrouter/feature_map.py (new)
def feature_for_task_type(task_type: str) -> str: ...

# src/strategist/guardrails.py
IMMUTABLE_PARAMS = frozenset({
    "risk.drawdown_circuit_breaker", "risk.max_exposure_pct", "executor.paper_mode",
    "llm.llm_daily_spend_caps", "risk.max_position_pct_hard_cap",
})
def _is_immutable(path: str) -> bool: ...  # exact match OR startswith(immutable + ".")
```

## Implementation order (TDD-ordered)
1. **`feature_map.py` + `test_openrouter_feature_map.py`** — write the failing test (known task_types → features, unknown → `default`), implement the pure map. Smallest, no dependencies.
2. **`schema.py` + `config/defaults.yaml`** — add `_default_llm_daily_spend_caps()` and the new field; update `defaults.yaml`. Update `test_config.py::test_llm_defaults` to the dict shape (RED → GREEN). Update/remove `test_env_override_llm`.
3. **`loader.py`** — remove the env-override entry; rewrite the validation block to iterate the dict (negative-value + missing-`default` guards). Add a validation test (negative per-feature cap → `ValueError`) to `test_config.py`.
4. **`spend_tracker.py` + `test_openrouter_spend_tracker.py`** — rewrite the 5 existing tests for the dict shape, then add the 3 acceptance tests (RED): **budget isolation** (spend on `narrative` does not reduce `regime_bias` remaining), **UTC-midnight reset** (monkeypatch `datetime.now` across a date boundary; spend resets), **unknown feature → `default`** (`budget_remaining("does_not_exist")` returns the `default` cap; `is_at_cap("does_not_exist")` uses the `default` cap). Implement the nested-dict tracker + `_cap_for` + `budget_remaining` to GREEN.
5. **`wrapper.py` + `test_openrouter_wrapper.py` + `test_openrouter.py`** — thread `feature_for_task_type(task_type)` into the cap-check, `add`, and log. Update the wrapper/integration tests' cap-zeroing to the dict shape. Confirm the `sentiment`→`narrative` block path still returns `(None, 0.0, True)` with no HTTP.
6. **`guardrails.py` + `prompt_template.py`** — swap the immutable path string, add `_is_immutable` prefix logic, update the prompt rule #5 text. Add a guardrails test: a decision targeting `llm.llm_daily_spend_caps.narrative` is filtered out (blocked). (Check `tests/unit/test_strategist_guardrails.py` if present and extend it.)
7. **`test_llm_cost_budget.py`** — point the default assertion at `["default"]`.
8. **DOC-008** — document the new schema.
9. Full gate: `make test` green; `make test-hl` green (shared config must not break HL); `make lint` clean.

## Test plan
Always via Makefile (never raw pytest). Inner loop = `make test-unit`; full Polymarket gate = `make test`; HL regression = `make test-hl`; fast check = `make lint`.
- **`test_openrouter_feature_map.py`** — `feature_for_task_type("sentiment") == "narrative"`, `..."strategy_review"/"strategy_major_review"/"regime_detection" == "regime_bias"`, `..."reflection" == "default"`, `..."totally_unknown" == "default"`.
- **`test_openrouter_spend_tracker.py`** (rewrite + 3 acceptance):
  - *isolation:* `t.add(0.9, "narrative")` then `t.budget_remaining("regime_bias") == 1.0` and `t.budget_remaining("narrative") == pytest.approx(0.1)`; `t.is_at_cap("regime_bias") is False`.
  - *midnight reset:* monkeypatch `spend_tracker.datetime` so `now().strftime("%Y-%m-%d")` returns day 1, `add`, then day 2 → `get_daily_spend("narrative") == 0.0` and `budget_remaining("narrative")` back to the full cap.
  - *unknown → default:* with `default` cap `1.0`, `budget_remaining("nope") == 1.0`; after `add(1.0, "nope")` (routes to the `nope` bucket but `_cap_for` uses `default`), `is_at_cap("nope") is True`.
  - keep the existing add/increment/would-exceed assertions, feature-scoped.
- **`test_openrouter_wrapper.py`** — `test_cap_reached_returns_fallback` with all per-feature caps `0.0` → `(None, 0.0, True)`, `mock_post.assert_not_called()`. Success path still records into the `narrative` bucket.
- **`tests/integration/test_openrouter.py`::test_daily_cap_enforced** — set the `narrative` (and/or `default`) cap below per-call cost; second call returns fallback.
- **`test_config.py`** — `test_llm_defaults` asserts the five keys + `["default"] == 1.00`; new validation test: a YAML/override with a negative per-feature cap raises `ValueError`.
- **`test_strategist_guardrails.py`** (if present) — a decision on `llm.llm_daily_spend_caps` OR `llm.llm_daily_spend_caps.narrative` is dropped.
- **Regression:** `make test-hl` — HL imports shared `src/config` + `src/openrouter`; confirm no HL test reads `llm_daily_spend_cap_usd` (grep showed none) so it must stay green.
- `make lint` clean.

## Documentation updates
- **`Docs/DOC-008-Developer_Setup_Guide.md`** — under **§3 Environment Variables** note that `POLYSCALPER_LLM_DAILY_SPEND_CAP_USD` is removed (per-feature caps are YAML-only now), and add a short **LLM budgets** subsection documenting the `llm:` block's `llm_daily_spend_caps` mapping: the five feature keys (`narrative`, `regime_bias`, `attribution`, `filter`, `default`), each a USD/day cap; unknown feature → `default`; tracking is in-memory per-process and resets at UTC midnight.
- **`CLAUDE.md`** — update the **Critical Parameters** line: `llm_daily_spend_cap_usd: $1.00` → `llm_daily_spend_caps: $1.00 per feature {narrative, regime_bias, attribution, filter, default}`.
- **Out of scope but worth a follow-up note (do NOT edit in this PR):** SPEC-000 (§ params table line 210), SPEC-007 (FR-05/NFR-04/AC-04), DOC-001/DOC-002 param tables, and the Testing-Scenario-Catalog entries all reference the old scalar name. Leaving these is acceptable for this S-sized story; flag a doc-sync follow-up.

## Do not touch
- **Output schema:** `src/contracts/narrative_signal.py` (`NarrativeSignal`) and `signal:narrative:{market_id}` are frozen — this story changes only the budget plumbing, never the signal.
- **Critical path:** never add cost/budget work onto Data→TA→Risk→Executor. LLM is Narrative/Strategist only, off the sync path.
- **`task_type_to_model`** and `routing.get_model_for_task_type` — model routing is unchanged; do not rename `task_type` keys or fold features into the model map.
- **`overrides.py`** — do NOT extend it to handle dict/3-part paths. Strategist must remain unable to mutate caps (guardrails already blocks the path).
- **Strategist `complete()` call** (`strategist_agent.py:87`) — the `system_prompt=/user_prompt=` vs `messages=` mismatch is a pre-existing bug, OUT OF SCOPE. Do not change the wrapper signature to accommodate it.
- **SDK isolation:** only `src/openrouter/*` may import `requests`/touch HTTP. `feature_map.py` is a pure dict; the tracker stays HTTP-free.
- **No Redis key** is added (in-memory tracking). Do not register anything in `src/redis_layer/keys.py` for this story — Story 227 adds the metrics keys.

## Pre-conditions / notes (each open question resolved with a concrete default)
- **Dict shape (replace vs augment; key taxonomy):** RESOLVED → `dict[str, float]` keyed by the spec's five feature names; per-feature caps **replace** the single global total (no aggregate cap on top). Tracker data model = `date → feature → usd`.
- **Unknown-feature fallback:** RESOLVED → fall back to the `"default"` key (set to `$1.00`), mirroring `routing.get_model_for_task_type`. Unknown `task_type` → `"default"` feature → `default` cap. Not unlimited, not hard-block.
- **Cross-process durability:** RESOLVED → stays in-memory / per-process (unchanged). Each `OpenRouterWrapper` instance keeps its own tracker (narrative builds one, strategist another). The acceptance bullets only require in-process isolation/reset/fallback. Cross-process Redis-backed budgets are explicitly deferred (much larger change; not in the spec). Document the limitation in DOC-008.
- **Env override:** RESOLVED → drop `POLYSCALPER_LLM_DAILY_SPEND_CAP_USD` (no clean float→dict mapping; per-feature env suffixes are scope creep). Remove the `_ENV_OVERRIDES` entry and the `test_env_override_llm` test. Caps are YAML-only.
- **Strategist override + guardrails reconciliation:** RESOLVED → keep caps immutable. Replace the exact-string `"llm.llm_daily_spend_cap_usd"` with `"llm.llm_daily_spend_caps"` and widen `validate_decisions` to a prefix match so per-feature sub-paths are also blocked. Do not extend `overrides.py`.
- **`is_at_cap` (>=) "allow-then-overshoot" semantic:** RESOLVED → keep the existing gate exactly (`is_at_cap` checked before each call; the last call before the cap may overshoot). The acceptance bullets do not ask to change it; preserving it keeps the wrapper diff minimal and existing tests' intent intact. (Story 227 may revisit.)
- **Backward-compat migration shim for the old scalar YAML:** RESOLVED → hard cutover. `config/defaults.yaml` is updated to the dict in the same PR, so `cls(**section_data)` never sees the stale scalar. No shim. (If an external YAML still carries `llm_daily_spend_cap_usd`, `cls(**section_data)` will `TypeError` on the unknown key — acceptable and loud; document the rename in DOC-008.)
- **`regime_bias` mapping:** RESOLVED → maps to the strategist's `strategy_review`/`strategy_major_review` task_types (the only LLM-reasoning-about-regime path today) plus the orphaned `regime_detection` key for forward-compat. It does NOT introduce a new LLM-based regime detector (the live `system:regime:current` regime is rule-based and untouched).
- **`attribution` / `filter` features:** RESOLVED → config cap keys only, no callers built in this story (future placeholders; the spec lists them but assigns them no live task_type). `feature_map.py` does not map any task_type to them yet.
- **Strategist `complete()` mismatch fix:** RESOLVED → file separately, not in this PR (decision #7). It does not block 226 because the strategist's wrapper is `None` by default and the broken branch never runs.
