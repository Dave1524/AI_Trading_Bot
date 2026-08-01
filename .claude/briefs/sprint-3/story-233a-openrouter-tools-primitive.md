# Brief: OpenRouter `complete_with_tools` primitive + tool registry + cost-per-decision key (Story 233a / AGT-08)
**Spec:** Notion Sprint 3 / Story 233a  **Track:** Polymarket  **Date:** 2026-06-05

> **Why this PR exists.** Story 233 (NarrativeAgent RAG + tool use) was split so the high-cognitive-load, runtime-flipping RAG loop (233b) builds on a tested, behavior-neutral foundation. **233a ships only the foundation:** an OpenRouter tool-calling primitive that is a *structural clone* of the existing `complete()` (same per-feature `is_at_cap` guard, same retry/backoff, same `spend_tracker.add`), a *static* tool registry + dispatcher over the existing `StubSocialSearch`, and a new `system:metrics:llm_cost_per_decision` Redis key helper. **The existing `complete()` and every one of its callers is untouched, nothing calls the new primitive yet, and no agent is rewired — so this lands with ZERO runtime change.** 233b will import these symbols to build the bounded loop; this brief must not introduce the loop, the agent wiring, or the config flag.

## Acceptance criteria
Verbatim from the story:
- `src/openrouter/client.py` gains `complete_with_tools()` that adds tools/tool_choice to the request body and returns the assistant message dict (with tool_calls) plus cost. The existing `complete()` is untouched.
- `src/openrouter/wrapper.py` gains `complete_with_tools()` that mirrors `complete()`'s per-feature budget cap-check (`is_at_cap` on the resolved `budget_feature`, wrapper.py:76), retry/backoff, and `spend_tracker.add`, returning `(msg | None, cost, from_fallback)`. `is_at_cap()`->`(None, 0.0, True)` short-circuits with NO HTTP call.
- `src/narrative/tools.py` defines `build_tool_definitions()` (static OpenRouter function-tool JSON for `fetch_news` + `get_market_context`) and `execute_tool(name, args, *, social_search, context_reader, market_id)` that dispatches `fetch_news` -> `social_search.search(keywords, market_id)` and `get_market_context` -> `context_reader(market_id)`, returning a compact JSON string. Pure functions, no LLM/Redis/agent dependency.
- `src/redis_layer/keys.py` gains `system_metrics_llm_cost_per_decision()` + a `KEY_REGISTRY` entry.
- `tests/unit/test_openrouter_tools.py` monkeypatches `requests.post` (pattern from `test_openrouter_client.py`) and asserts: request body carries tools+tool_choice; tool_calls are surfaced from the response; cap short-circuits with no HTTP call; keys registry round-trip. Tool dispatch + JSON-shape covered with `StubSocialSearch` and a fake `context_reader` callable.

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Three separable concerns ship as three units: the HTTP body/parse for tool calls (client), the cap/retry/spend facade (wrapper), and the *pure* tool registry/dispatch (tools). No unit knows another's transport. | `src/openrouter/client.py`, `src/openrouter/wrapper.py`, `src/narrative/tools.py` |
| O — OCP | A new tool = add one dict to `build_tool_definitions()` + one branch in `execute_tool` dispatch; the client/wrapper need no change. A new news provider = a new `SocialSearchInterface` impl injected as `social_search`. | `src/narrative/tools.py` |
| L — LSP | `complete_with_tools` returns the *same* `(payload, cost, from_fallback)` tri-shape contract as `complete()` (only the success payload type differs: `dict` vs `str`); the cap/fallback short-circuit is identical, so 233b's loop can reason about it exactly like `complete()`. The new metrics key write is failure-isolated and never alters a return contract. | `src/openrouter/wrapper.py` |
| I — ISP | `tools.py` depends only on the focused `SocialSearchInterface.search(keywords, market_id)` and a `Callable[[str], dict]` context reader — not on the whole agent, not on Redis, not on the wrapper. | `src/narrative/tools.py` |
| D — DIP | SDK/`requests` stays inside `src/openrouter/*` (the adapter boundary). `tools.py` depends solely on injected abstractions (`social_search`, `context_reader`) and never imports `requests` or parses a `tool_calls` message-dict. | `src/narrative/tools.py` → injected interfaces; `src/openrouter/client.py` → `requests` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/openrouter/client.py` | adapter (SDK boundary — `requests`) | `LLMConfig` |
| `src/openrouter/wrapper.py` | adapter facade | `OpenRouterClient`, `DailySpendTracker`, `feature_for_task_type`, `get_model_for_task_type` |
| `src/narrative/tools.py` | logic (pure) | `SocialSearchInterface` (type only), an injected `context_reader` callable, stdlib `json` |
| `src/redis_layer/keys.py` | shared interface | nothing |
| `tests/unit/test_openrouter_tools.py` | test | `OpenRouterClient`, `OpenRouterWrapper`, `narrative.tools`, `narrative.social_search`, `redis_layer.keys` |

## Files to modify
- **`src/openrouter/client.py`** — add `complete_with_tools(model_id, messages, tools, *, tool_choice="auto", max_tokens=1024, temperature=0.3) -> tuple[dict[str, Any], float]`. Body construction is identical to `complete()` (`model`, `messages`, `max_tokens`, `temperature`) **plus** `"tools": tools` and `"tool_choice": tool_choice`. Reuse the same `_get_api_key()`, headers, `requests.post(url, json=body, headers=headers, timeout=self._timeout)`, and `response.raise_for_status()`. Return the **assistant message dict** via a new `_extract_message(data) -> dict` helper (returns `data["choices"][0]["message"]` or `{"role": "assistant", "content": ""}` on empty choices — must preserve `tool_calls` when present) and `cost_usd` via the **existing** `_extract_cost(data)`. **Do not modify `complete()`, `_extract_content`, or `_extract_cost`.** Raises mirror `complete()` (`ValueError`, `requests.Timeout`, `requests.HTTPError`).
- **`src/openrouter/wrapper.py`** — add `complete_with_tools(task_type, messages, *, tools, tool_choice="auto", max_tokens=1024, temperature=0.3, decision_id=None, feature=None) -> tuple[dict | None, float, bool]`. **Structurally clone `complete()` (lines 49–139):**
  - Resolve `budget_feature = feature_for_task_type(task_type)` and `experiment_feature = feature if feature is not None else task_type` (wrapper.py:71–73 — unchanged logic).
  - **Cap check first (the wrapper.py:76 guard):** `if self._spend_tracker.is_at_cap(budget_feature): ... self._emit_llm_call(decision_id, experiment_feature, 0.0); return None, 0.0, True` — **no HTTP call on this path.**
  - `model_id = get_model_for_task_type(task_type, self._llm_config)`; same `base_delay`/`max_delay`; same `for attempt in range(_MAX_RETRIES)` loop.
  - In the try: `msg, cost_usd = self._client.complete_with_tools(model_id=model_id, messages=messages, tools=tools, tool_choice=tool_choice, max_tokens=max_tokens, temperature=temperature)`, then `self._spend_tracker.add(cost_usd, budget_feature)`, `self._reset_failure_state()`, `self._emit_llm_call(decision_id, experiment_feature, cost_usd)`, `return msg, cost_usd, False`.
  - **Identical** `except` arms for `requests.Timeout`, `requests.HTTPError` (4xx-except-429 → no retry; else backoff via `time.sleep(min(base_delay * (2**attempt), max_delay))`), `ValueError`, and the catch-all `Exception` — each returning `(None, 0.0, True)` on terminal failure, matching `complete()` exactly. Reuse the existing `_record_failure`, `_reset_failure_state`, `_emit_llm_call` helpers; **add no new ones.**
  - To avoid duplicating ~90 lines, **prefer extracting the shared retry skeleton** into a private `_run_with_retries(call: Callable[[], tuple[PayloadT, float]]) -> tuple[PayloadT | None, float, bool]` that both `complete()` and `complete_with_tools()` delegate to (cap-check + emit stays in each public method so the per-feature semantics are explicit). If extraction risks touching `complete()`'s behavior, fall back to a faithful copy — but the copy must stay byte-for-byte equivalent in control flow. **Either way, `complete()`'s observable behavior must not change** (its existing tests in `tests/unit/test_openrouter_wrapper.py` must stay green untouched).
- **`src/redis_layer/keys.py`** — add helper (place next to the other `system_metrics_llm_*` helpers around line 147):
  ```python
  def system_metrics_llm_cost_per_decision() -> str:
      """Hash: rolling per-decision LLM cost snapshot for the dashboard.

      Fields (written best-effort by the consumer): last_cost_usd, last_market_id,
      last_turns, decisions, cumulative_usd, ts. New in Story 233a; no writer ships
      in 233a (the NarrativeAgent RAG loop in 233b writes it).
      """
      return "system:metrics:llm_cost_per_decision"
  ```
  Add to `KEY_REGISTRY` (next to the other `system:metrics:llm_*` rows, ~line 294): `"system:metrics:llm_cost_per_decision": "hash",`. **This is the only soft-shared touch-point with Story 232 (also purely additive to `keys.py` + `KEY_REGISTRY`) — rebase-check only, no logical collision.**

## Files to create
- **`src/narrative/tools.py`** — pure tool registry + dispatcher (no `requests`, no Redis, no agent, no wrapper import):
  - `build_tool_definitions() -> list[dict]` — returns the static OpenRouter/OpenAI function-tool JSON for two tools:
    - `fetch_news`: params `{"keywords": {"type": "array", "items": {"type": "string"}}}`, `required: ["keywords"]` — "Fetch recent social/news posts relevant to the market for the given keywords."
    - `get_market_context`: params `{}` (no args; `market_id` is bound by the caller, not the LLM), `required: []` — "Return current market context (odds, liquidity) for the active market."
    Each entry is `{"type": "function", "function": {"name": ..., "description": ..., "parameters": {"type": "object", "properties": {...}, "required": [...]}}}`.
  - `execute_tool(name: str, args: dict, *, social_search: SocialSearchInterface, context_reader: Callable[[str], dict], market_id: str) -> str` — dispatch:
    - `fetch_news` → `posts = social_search.search(args.get("keywords", []), market_id)`; serialize each `SocialPost` to a compact dict (`{"text", "source", "timestamp", "velocity_score"}`) and `return json.dumps({"posts": [...]}, separators=(",", ":"))`. (`StubSocialSearch.search` returns `[]` → `{"posts":[]}`.)
    - `get_market_context` → `return json.dumps(context_reader(market_id), separators=(",", ":"))`.
    - unknown `name` → `return json.dumps({"error": f"unknown tool: {name}"}, separators=(",", ":"))` (never raise — the loop in 233b must be able to feed *something* back as a tool message).
  - Import `SocialSearchInterface` and `SocialPost` from `narrative.social_search` for the type hint only; import `Callable` from `collections.abc`. **No other imports beyond `json`.**
- **`tests/unit/test_openrouter_tools.py`** — covers the client primitive, the wrapper facade, the pure dispatch, and the keys round-trip (see Test plan).

## New interfaces
```python
# src/openrouter/client.py
def complete_with_tools(
    self,
    model_id: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    *,
    tool_choice: str = "auto",
    max_tokens: int = 1024,
    temperature: float = 0.3,
) -> tuple[dict[str, Any], float]:
    """Chat completion with function tools; return (assistant_message, cost_usd).

    Body is complete()'s body plus {"tools": tools, "tool_choice": tool_choice}.
    assistant_message is data["choices"][0]["message"] verbatim — i.e.
    {"role": "assistant", "content": str | None, "tool_calls": [...]?}.
    Raises ValueError / requests.Timeout / requests.HTTPError like complete().
    complete() itself is untouched."""

# src/openrouter/wrapper.py
def complete_with_tools(
    self,
    task_type: str,
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]],
    tool_choice: str = "auto",
    max_tokens: int = 1024,
    temperature: float = 0.3,
    decision_id: str | None = None,
    feature: str | None = None,
) -> tuple[dict | None, float, bool]:
    """Returns (assistant_message, cost_usd, from_fallback). Mirrors complete():
    resolves budget_feature = feature_for_task_type(task_type); per-feature
    is_at_cap() short-circuit -> (None, 0.0, True) with NO HTTP call; identical
    retry/backoff; spend_tracker.add(cost, budget_feature) on success; Story-227
    _emit_llm_call on success and cap paths. from_fallback=True (message None) on
    cap / timeout / non-retryable error."""

# src/narrative/tools.py
def build_tool_definitions() -> list[dict]: ...
def execute_tool(
    name: str,
    args: dict,
    *,
    social_search: SocialSearchInterface,      # narrative.social_search
    context_reader: Callable[[str], dict],     # collections.abc.Callable
    market_id: str,
) -> str: ...

# src/redis_layer/keys.py
def system_metrics_llm_cost_per_decision() -> str:
    """Hash: {last_cost_usd, last_market_id, last_turns, decisions, cumulative_usd, ts}."""
    return "system:metrics:llm_cost_per_decision"
```

## Test plan
All tests in **`tests/unit/test_openrouter_tools.py`**; run via `make test-unit` (PYTHONPATH=src). Monkeypatch HTTP with `@patch("openrouter.client.requests.post")` and `patch.dict(os.environ, {"POLYSCALPER_OPENROUTER_API_KEY": "sk-test"})`, exactly as `test_openrouter_client.py` does.

**Client primitive — `complete_with_tools` (AC-1):**
- `test_request_body_carries_tools_and_tool_choice` — patch `requests.post` to return a 200 with a `tool_calls` message; call `client.complete_with_tools(model_id=..., messages=[...], tools=build_tool_definitions())`. Assert `mock_post.call_args[1]["json"]["tools"] == build_tool_definitions()` and `["json"]["tool_choice"] == "auto"`, and that `timeout`/`Authorization` headers are set (parity with the existing client test).
- `test_tool_calls_surfaced_from_response` — mock `json` returns `{"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "fetch_news", "arguments": "{\"keywords\":[\"btc\"]}"}}]}}], "usage": {"cost": 0.002}}`. Assert returned `msg["tool_calls"][0]["function"]["name"] == "fetch_news"` and `cost == 0.002`.
- `test_empty_choices_returns_assistant_stub` — mock `{"choices": [], "usage": {}}`; assert `msg == {"role": "assistant", "content": ""}` and `cost == 0.0` (no crash).

**Wrapper facade — `complete_with_tools` (AC-2):**
- `test_cap_short_circuits_no_http_call` — construct `OpenRouterWrapper(GlobalConfig(...))`, force `wrapper._spend_tracker` at cap for the `narrative` feature (call `wrapper._spend_tracker.add(<cap>, "narrative")` using the configured cap, or monkeypatch `is_at_cap` to return `True`). Call `complete_with_tools("sentiment", [...], tools=...)`; assert returns `(None, 0.0, True)` **and** `mock_post.assert_not_called()`. Confirms the `sentiment`→`narrative` budget resolution (feature_map) and the wrapper.py:76 guard.
- `test_success_returns_message_cost_no_fallback` — patch `requests.post` to a 200 with a `tool_calls` message + `usage.cost`; assert `(msg, cost, from_fallback)` has `from_fallback is False`, `msg["tool_calls"]` present, and that the per-feature spend was recorded (`wrapper._spend_tracker.get_daily_spend("narrative") == cost`).
- `test_timeout_returns_fallback_tuple` — `mock_post.side_effect = requests.Timeout(...)`; assert `(None, 0.0, True)`.
- *(Optional parity guard)* `test_existing_complete_unchanged` — a smoke call to `complete("sentiment", [...])` against a mocked 200 still returns `(content_str, cost, False)`, proving the refactor (if `_run_with_retries` is extracted) left `complete()` intact.

**Pure dispatch — `tools.py` (AC-3):**
- `test_build_tool_definitions_shape` — assert two tools named `fetch_news` and `get_market_context`, each `{"type": "function", "function": {...}}` with a `parameters` object; `fetch_news` requires `keywords`.
- `test_execute_fetch_news_with_stub` — `execute_tool("fetch_news", {"keywords": ["btc"]}, social_search=StubSocialSearch(), context_reader=lambda mid: {}, market_id="m1")` → `json.loads(result) == {"posts": []}`.
- `test_execute_fetch_news_serializes_posts` — use a fake `SocialSearchInterface` subclass whose `search` returns one `SocialPost(text="t", source="x", timestamp=1.0, velocity_score=0.5)`; assert the parsed `posts[0]` carries `text/source/timestamp/velocity_score`.
- `test_execute_get_market_context_uses_reader` — fake `context_reader = lambda mid: {"odds": 0.5, "liquidity": 9000, "market_id": mid}`; assert `json.loads(execute_tool("get_market_context", {}, ..., market_id="m9"))["market_id"] == "m9"`.
- `test_execute_unknown_tool_returns_error_json` — `execute_tool("nope", {}, ...)` → parsed `{"error": "unknown tool: nope"}` (no exception).

**Keys round-trip (AC-4):**
- `test_cost_per_decision_key_registry_roundtrip` — `from redis_layer.keys import system_metrics_llm_cost_per_decision, KEY_REGISTRY`; assert `system_metrics_llm_cost_per_decision() == "system:metrics:llm_cost_per_decision"` and `KEY_REGISTRY[system_metrics_llm_cost_per_decision()] == "hash"`.

**Regression (no new test needed, just must stay green):** `tests/unit/test_openrouter_client.py` and `tests/unit/test_openrouter_wrapper.py` unchanged and passing — proves `complete()` and the client's existing methods are untouched.

## Out of scope
- **The RAG loop itself** (`src/narrative/rag.py`, `analyze_with_tools`, the ≤3-turn bound, neutral fallback) — that is **Story 233b** and the only hard downstream edge. Do **not** create `rag.py` here.
- **Agent wiring** — do **not** touch `src/agents/narrative_agent.py`; no call to `complete_with_tools`, no `_build_market_context` refactor, no per-decision cost write. The new key has **no writer in 233a** (233b writes it).
- **Config** — do **not** add `rag_enabled` / `rag_max_turns` to `src/config/schema.py` or `config/defaults.yaml` (those land in 233b, which flips `rag_enabled=true` on merge).
- **`NarrativeSignal`** (`src/contracts/narrative_signal.py`), `write_narrative_signal`, and `sentiment.analyze_sentiment` — all untouched.
- **Real news providers** — `fetch_news` dispatches to the injected `social_search`; `StubSocialSearch` (returns `[]`) is the only impl. Real X/Reddit adapters remain post-MVP (SPEC-005 AC-04).
- **Track-boundary reminder:** all new code is Polymarket-side; **no imports from `src/venues/` or `src/domain/`**, and the SDK-isolation rule holds — only `src/openrouter/*` may import `requests` or hit HTTP. `tools.py` must depend solely on injected callables and must **not** parse the `tool_calls` message-dict or carry any HTTP concern.

## Definition of done
- `make test-unit` passes, including all new cases in `tests/unit/test_openrouter_tools.py`; `make test` (Polymarket suite) green.
- `make lint` clean.
- `tests/unit/test_openrouter_client.py` and `tests/unit/test_openrouter_wrapper.py` pass **without modification** — proving `complete()` and the existing client methods are behavior-neutral.
- All five acceptance criteria met: client `complete_with_tools` adds tools/tool_choice and returns `(message_dict, cost)`; wrapper `complete_with_tools` mirrors the per-feature cap (`is_at_cap` on `feature_for_task_type("sentiment")=="narrative"`)/retry/spend and short-circuits with no HTTP call at cap; `tools.py` provides pure `build_tool_definitions()` + `execute_tool()` over `StubSocialSearch` + an injected `context_reader`; `system_metrics_llm_cost_per_decision()` + its `"hash"` `KEY_REGISTRY` entry exist; tests assert body carries tools+tool_choice, tool_calls surfaced, cap short-circuit (no HTTP), keys round-trip, and dispatch JSON shape.
- **Zero runtime change**: no production caller invokes the new primitive, no agent is rewired, no config key added — the system behaves identically to pre-merge. 233b is unblocked with a tested foundation.

### Documentation updates (light — full schema doc lands with the writer in 233b)
- CLAUDE.md Redis schema (Polymarket section): add `system:metrics:llm_cost_per_decision` — per-decision LLM cost snapshot (hash; writer arrives in 233b).
- `memory/interfaces.md`: append `OpenRouterClient.complete_with_tools`, `OpenRouterWrapper.complete_with_tools`, `narrative.tools.{build_tool_definitions, execute_tool}`, and the new key helper (ISO date 2026-06-05).
- DOC-004 implementation-log entry noting 233a foundation shipped, 233b pending.