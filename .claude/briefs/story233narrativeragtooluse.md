# Brief: NarrativeAgent RAG + structured tool use (Story 233 / AGT-08)
**Spec:** Notion Sprint 3 / Story 233 (AGT-08)  **Track:** Polymarket  **Date:** 2026-06-03

## Acceptance criteria
Verbatim from the story:
- LLM call uses **tool definitions** (`fetch_news`, `get_market_context`)
- Daily spend cap from `llm_daily_spend_cap_usd` enforced
- Tool-call loop **bounded (max 3 turns)** with **rule-based fallback to neutral** on timeout
- **Output schema unchanged** — still writes `signal:narrative:{market_id}`
- LLM **cost per decision** logged to `system:metrics:llm_cost_per_decision`

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Tool registry/execution, the bounded loop, and the agent are separate: tools wrap existing providers; the loop orchestrates; the agent just calls it | `src/narrative/tools.py`, `src/narrative/rag.py`, `src/agents/narrative_agent.py` |
| O — OCP | New tool = register a `Tool` in the registry; the loop and LLM client need no change. New news provider = new `SocialSearchInterface` impl | `src/narrative/tools.py` |
| L — LSP | `analyze_with_tools(...)` returns the same `NarrativeSignal` as `analyze_sentiment(...)`; agent swap is transparent; falls back to neutral identically | `src/narrative/rag.py` |
| I — ISP | Tools depend on focused providers (`SocialSearchInterface.search`, a context reader callable); the loop depends only on `OpenRouterWrapper.complete_with_tools` | `src/narrative/tools.py` |
| D — DIP | RAG loop depends on `OpenRouterWrapper` (never `requests`); SDK/`requests` stays in `src/openrouter/` adapter layer | `src/narrative/rag.py` → `src/openrouter/wrapper.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/openrouter/client.py` | adapter (SDK boundary — `requests`) | `LLMConfig` |
| `src/openrouter/wrapper.py` | adapter facade | `OpenRouterClient`, `DailySpendTracker` |
| `src/narrative/tools.py` | logic | `SocialSearchInterface`, a market-context reader callable |
| `src/narrative/rag.py` | logic (orchestration) | `OpenRouterWrapper`, `narrative.tools`, `NarrativeSignal` |
| `src/agents/narrative_agent.py` | agent | `rag.analyze_with_tools` (or `sentiment.analyze_sentiment` when `rag_enabled=False`) |
| `src/redis_layer/keys.py` | shared interface | nothing |

## Files to modify
- `src/openrouter/client.py` — add `complete_with_tools(model_id, messages, tools, max_tokens, temperature) -> tuple[dict, float]` returning the **assistant message dict** (`content` + optional `tool_calls`) and `cost_usd`. Include `tools`/`tool_choice="auto"` in the request body. Leave existing `complete()` untouched.
- `src/openrouter/wrapper.py` — add `complete_with_tools(task_type, messages, tools, max_tokens, temperature) -> tuple[dict | None, float, bool]` mirroring `complete()`'s cap-check (`is_at_cap()`), retry/backoff, `spend_tracker.add(cost)`, and failure handling. On cap/timeout/fallback → `(None, 0.0, True)`.
- `src/agents/narrative_agent.py` — in `_analyze_market`, call `analyze_with_tools(...)` when `config.narrative_agent.rag_enabled` else keep `analyze_sentiment(...)`; after producing the signal, write per-decision cost via the new metrics helper. Refactor `_build_market_context` into a reusable callable passed to the `get_market_context` tool (so the tool and the prompt share one context source).
- `src/config/schema.py` — add `rag_enabled: bool = True` and `rag_max_turns: int = 3` to `NarrativeAgentConfig`.
- `config/defaults.yaml` — add `narrative_agent.rag_enabled: true` and `narrative_agent.rag_max_turns: 3`.
- `src/redis_layer/keys.py` — add `system_metrics_llm_cost_per_decision() -> "system:metrics:llm_cost_per_decision"` + registry entry (hash).

## Files to create
- `src/narrative/tools.py` — tool schema builders + dispatcher:
  - `build_tool_definitions() -> list[dict]` (OpenAI/OpenRouter function-tool JSON for `fetch_news`, `get_market_context`).
  - `execute_tool(name, arguments, *, social_search, context_reader, market_id) -> str` (returns a compact JSON string for the tool message). `fetch_news` → `social_search.search(keywords, market_id)`; `get_market_context` → `context_reader(market_id)`.
- `src/narrative/rag.py` — `analyze_with_tools(market_id, *, wrapper, config, social_search, context_reader) -> NarrativeSignal`: the bounded (≤ `rag_max_turns`) tool-use loop; parses the final `BIAS/CONFIDENCE` line via the existing `sentiment._parse_llm_response`; neutral fallback on cap/timeout/limit/parse-failure. Returns `(signal, cost_usd)` or sets cost via callback — see interface below.
- `tests/unit/test_narrative_rag.py` — loop with a stubbed wrapper: tool-call turn → tool result → final answer; max-turns bound; cap → neutral; timeout → neutral; output schema preserved.
- `tests/unit/test_openrouter_tools.py` — `complete_with_tools` request body includes `tools`; parses `tool_calls`; cap short-circuits to fallback.

## New interfaces
```python
# src/openrouter/wrapper.py
def complete_with_tools(self, task_type: str, messages: list[dict],
                        tools: list[dict], max_tokens: int = 1024,
                        temperature: float = 0.3) -> tuple[dict | None, float, bool]:
    """Returns (assistant_message, cost_usd, from_fallback).
    assistant_message = {"role":"assistant","content":str|None,"tool_calls":[...]}.
    from_fallback=True (and message None) on cap/timeout/non-retryable error."""

# src/narrative/rag.py
def analyze_with_tools(
    market_id: str, *, wrapper: OpenRouterWrapper, config: NarrativeAgentConfig,
    social_search: SocialSearchInterface, context_reader: Callable[[str], dict],
) -> tuple[NarrativeSignal, float]:
    """Bounded tool-use loop (≤ config.rag_max_turns). Returns (signal, total_cost_usd).
    Neutral NarrativeSignal (bias=NEUTRAL, conf=0, source=fallback) on
    cap/timeout/turn-limit/parse-failure. Enforces max_analysis_latency_ms."""

# src/narrative/tools.py
def build_tool_definitions() -> list[dict]: ...
def execute_tool(name: str, arguments: dict, *, social_search, context_reader, market_id: str) -> str: ...

# src/redis_layer/keys.py
def system_metrics_llm_cost_per_decision() -> str:
    """Hash: {last_cost_usd, last_market_id, last_turns, decisions, cumulative_usd, ts}."""
    return "system:metrics:llm_cost_per_decision"
```

**Loop shape** (`analyze_with_tools`): start `messages = [system, user(market context)]` + `tools = build_tool_definitions()`. For `turn in range(rag_max_turns)`: check latency budget (`max_analysis_latency_ms`) → neutral if over; `msg, cost, fb = wrapper.complete_with_tools("sentiment", messages, tools, ...)`; accumulate cost; if `fb or msg is None` → neutral(fallback); append `msg`; if `msg.tool_calls`: for each, `execute_tool(...)`, append a `{"role":"tool","tool_call_id":...,"content":...}` message, continue; else parse `content` → `NarrativeSignal(source=llm)` and return with accumulated cost. After the loop without a final answer → neutral. The wrapper's own `is_at_cap()` guard enforces the spend cap before every turn.

## Implementation order
1. **keys.py** — `system_metrics_llm_cost_per_decision()` + registry.
2. **OpenRouter tool support** — `test_openrouter_tools.py` first; stub `OpenRouterClient.complete`/HTTP via a fake; assert body carries `tools` and `tool_calls` parsed; wrapper cap short-circuit. Implement `client.complete_with_tools` + `wrapper.complete_with_tools`.
3. **tools.py** — `build_tool_definitions` + `execute_tool` (reuse `StubSocialSearch`; `context_reader` = the refactored market-context fn). Unit test dispatch + JSON shape.
4. **rag.py** — `analyze_with_tools` bounded loop; `test_narrative_rag.py` drives a stubbed wrapper through: (a) tool turn then final answer, (b) max-turns exhaustion → neutral, (c) cap → neutral, (d) timeout → neutral. Reuse `sentiment._parse_llm_response` and `sentiment._neutral_signal`.
5. **agent wiring + cost metric** — `narrative_agent._analyze_market` calls `analyze_with_tools` when `rag_enabled`, writes `system:metrics:llm_cost_per_decision`, then `write_narrative_signal` (unchanged). Config flag + YAML.

## Test plan
- `make test` (Polymarket brief).
- `test_openrouter_tools.py`: monkeypatch `requests.post` (or inject a fake client) — body includes `tools`, `tool_choice`; `tool_calls` surfaced; `is_at_cap()` → `(None,0,True)` with no HTTP call.
- `test_narrative_rag.py`: stub `OpenRouterWrapper.complete_with_tools` with a scripted sequence; assert (1) tool executed and result fed back, (2) ≤ `rag_max_turns` calls, (3) final `NarrativeSignal` schema identical (`bias/confidence/source/from_fallback/summary`), (4) cap/timeout/turn-limit → neutral fallback, (5) returned cost = sum of per-turn costs.
- Existing `test_narrative_signal.py` / `test_narrative_sentiment.py` stay green (single-shot path intact behind `rag_enabled=False`).
- `make lint` clean.

## Documentation updates
- `memory/interfaces.md` — append `complete_with_tools`, `analyze_with_tools`, `narrative.tools` exports, and `system:metrics:llm_cost_per_decision` (ISO date).
- CLAUDE.md Redis schema (Polymarket section) — add `system:metrics:llm_cost_per_decision`.
- DOC-004 implementation-log entry; DOC-009 lesson if the tool-loop budget interaction surfaces anything new.

## Do not touch
- **SDK isolation**: only `src/openrouter/*` may import `requests` / hit the LLM HTTP API. `narrative/rag.py` and `narrative/tools.py` depend on `OpenRouterWrapper` — never `requests`, never raw HTTP.
- Do **not** change `NarrativeSignal` (`src/contracts/narrative_signal.py`) or `write_narrative_signal` — output schema is frozen by acceptance.
- Keep narrative strictly **off the critical path** (async loop only; never block Data→TA→Risk→Executor).
- Respect the existing 3s LLM timeout (`llm_timeout_sec`) and per-call cap check — do not widen them for the loop; the bound is `rag_max_turns`, not longer calls.

## Pre-conditions / notes (decisions to confirm at checkpoint)
- **Spend cap is per-call today** (`DailySpendTracker.is_at_cap()` checked inside `complete()` and reused by `complete_with_tools`); the loop inherits it (cap reached mid-loop → neutral fallback). Tracker is in-memory/process-local (unchanged).
- **`get_market_context` tool** reuses the agent's existing context read (odds from `market:{id}:odds`, liquidity from `market:{id}:liquidity`); `fetch_news` reuses `StubSocialSearch` (returns `[]` today — real X/Reddit adapters are post-MVP per SPEC-005 AC-04). ⚠️ Decision: ship with stub news (loop still exercises tool-use end-to-end) vs. block on a real provider. Default = stub.
- **`rag_enabled` default**: `True` (story wants the upgrade live), single-shot `analyze_sentiment` retained as the `False` fallback path. ⚠️ confirm default.
- `system:metrics:llm_cost_per_decision` is a **new** key (no `system:metrics:*` exists). Shape = hash (see interface).
- Redis keys referenced: `signal:narrative:{market_id}`, `market:{id}:odds`, `market:{id}:liquidity`, `pipeline:active_market_ids`, `learner:health`, `learner:weights:history` (all exist); **new**: `system:metrics:llm_cost_per_decision`. Schema audit: PASS.
