# Brief: Bounded RAG loop + NarrativeAgent wiring + cost-per-decision metric (Story 233b / AGT-08)
**Spec:** Notion Sprint 3 / Story 233b  **Track:** Polymarket  **Date:** 2026-06-05

> **Hard dependency: 233a must be merged first.** 233b consumes three primitives that 233a introduces and that DO NOT exist in the tree today (verified):
> - `OpenRouterWrapper.complete_with_tools(task_type, messages, tools, max_tokens, temperature) -> tuple[dict | None, float, bool]` (`src/openrouter/wrapper.py`)
> - `src/narrative/tools.py` — `build_tool_definitions() -> list[dict]` and `execute_tool(name, arguments, *, social_search, context_reader, market_id) -> str`
> - `system_metrics_llm_cost_per_decision() -> "system:metrics:llm_cost_per_decision"` + its `KEY_REGISTRY` entry (`src/redis_layer/keys.py`)
>
> If any are absent at `/implement` time, STOP — 233a is not landed. Do not re-implement them here; this brief is the integration seam only.

## Acceptance criteria
Verbatim from the story:
- `src/narrative/rag.py` defines `analyze_with_tools(market_id, *, wrapper, config, social_search, context_reader) -> (NarrativeSignal, cost)`: the ≤ `rag_max_turns` loop. Per turn: latency-budget check (`max_analysis_latency_ms`), `wrapper.complete_with_tools('sentiment', ...)`, accumulate cost; if `tool_calls` → `execute_tool` + append tool messages + continue; else parse content via `sentiment._parse_llm_response` → `NarrativeSignal(source=llm)`.
- Neutral-fallback matrix: cap mid-loop, timeout, turn-limit-exhausted-without-final-answer, and parse-failure each return `sentiment._neutral_signal` — degrade to neutral, never raise.
- Output schema frozen (acceptance #4): the final-answer path constructs the identical 7-field `NarrativeSignal` as `analyze_sentiment`; `NarrativeSignal` (`src/contracts/narrative_signal.py`) and `write_narrative_signal` must NOT change. A reviewer diffs the two construction sites.
- `narrative_agent._analyze_market` branches on `config.narrative_agent.rag_enabled`: true → `analyze_with_tools`, false → existing `analyze_sentiment`. `_build_market_context` is refactored into a reusable callable passed as `context_reader` so the tool and the prompt share one source.
- After producing the signal, the agent writes `system:metrics:llm_cost_per_decision` (via `system_metrics_llm_cost_per_decision()` from 233a) using Story 227's best-effort, failure-isolated pattern.
- `rag_enabled` (default true) + `rag_max_turns` (default 3) added to `NarrativeAgentConfig` (`src/config/schema.py`) and `config/defaults.yaml`.
- `tests/unit/test_narrative_rag.py` drives a stubbed wrapper through: (a) tool turn then final answer (tool executed + result fed back), (b) max-turns exhaustion → neutral, (c) cap → neutral, (d) timeout → neutral, (e) output schema identical to single-shot, (f) returned cost = sum of per-turn costs. Existing `test_narrative_sentiment.py` / `test_narrative_signal.py` stay green via the `rag_enabled=False` single-shot path.

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | The loop orchestration (`rag.analyze_with_tools`) is the only new responsibility. Parsing, neutral-signal minting, tool schemas, and tool dispatch all live elsewhere (`sentiment.py`, `tools.py`); the agent only routes and writes the cost metric. | `src/narrative/rag.py` |
| O — OCP | Switching narrative from single-shot to multi-turn is a config flip (`rag_enabled`), not a code change at the call site. New tool = register in `build_tool_definitions()` (233a); the loop is tool-agnostic. | `src/agents/narrative_agent.py`, `src/narrative/tools.py` |
| L — LSP | `analyze_with_tools(...)` returns the **identical** `NarrativeSignal` shape as `analyze_sentiment(...)`; `_analyze_market` can substitute one for the other transparently and both degrade to `_neutral_signal` identically. | `src/narrative/rag.py` |
| I — ISP | The loop depends only on `OpenRouterWrapper.complete_with_tools` and a narrow `context_reader: Callable[[str], dict]`; it never sees `RedisClient`/`RedisOperations` or the agent. `fetch_news` depends only on `SocialSearchInterface.search`. | `src/narrative/rag.py` |
| D — DIP | `rag.py` depends on the `OpenRouterWrapper` facade for ALL HTTP — never `requests`, never raw `tool_calls` JSON parsing at this layer (233a's `client.complete_with_tools` owns that). The agent injects `wrapper`/`social_search`/`context_reader`. | `src/narrative/rag.py` → `src/openrouter/wrapper.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/openrouter/wrapper.py` | adapter facade (233a) | `OpenRouterClient`, `DailySpendTracker` — **read-only here**, do not modify in 233b |
| `src/narrative/tools.py` | logic (233a) | `SocialSearchInterface`, a `context_reader` callable — **read-only here** |
| `src/narrative/sentiment.py` | logic | reused verbatim: `_parse_llm_response`, `_neutral_signal`, `_SYSTEM_PROMPT`, `_build_user_prompt` — **do not modify** |
| `src/narrative/rag.py` | logic (orchestration) — **NEW** | `OpenRouterWrapper`, `narrative.tools`, `narrative.sentiment`, `NarrativeSignal`, `NarrativeAgentConfig` |
| `src/agents/narrative_agent.py` | agent | `rag.analyze_with_tools` (when `rag_enabled`) else `sentiment.analyze_sentiment`; `system_metrics_llm_cost_per_decision`; `record`-style best-effort write |
| `src/config/schema.py` | config | nothing (additive dataclass fields) |
| `config/defaults.yaml` | config | nothing |

## Files to modify
- **`src/agents/narrative_agent.py`**
  - Imports: add `from narrative.rag import analyze_with_tools` and `from redis_layer.keys import system_metrics_llm_cost_per_decision` (alongside the existing `from narrative.sentiment import analyze_sentiment` at line 22 and the `redis_layer.keys` import block at line 27). The existing `now_timestamp` import is already present (line 34).
  - **`_analyze_market` (line 159):** branch on `self._narrative_config.rag_enabled`.
    - `True` →
      ```python
      with self.latency_writer.track_stage(cycle_id, "narrative_agent", "sentiment_analysis"):
          signal, cost_usd = analyze_with_tools(
              market_id,
              wrapper=self._wrapper,
              config=self._narrative_config,
              social_search=self._social_search,
              context_reader=self._build_market_context,
          )
      ```
    - `False` → keep the EXACT existing block: `context = self._build_market_context(market_id)` then `signal = analyze_sentiment(market_id=market_id, market_context=context, wrapper=self._wrapper, config=self._narrative_config)` (cost is not returned by the single-shot path; treat as `0.0` for the metric, or skip the cost write on the single-shot branch — see note below).
    - Then the existing `write_narrative_signal(...)` `weight_update` track-stage block is UNCHANGED for both branches.
  - **Cost metric write (AC #5):** after the signal is produced on the RAG branch, call a small private helper `self._write_cost_per_decision(market_id, cost_usd, signal)` that mirrors Story 227's failure-isolated pattern (see `_emit_llm_call` in `wrapper.py` and `record_llm_call` in `experiments/llm_call_log.py`): wrap the whole write in `try/except Exception` and `logger.warning("cost_per_decision write failed (swallowed): %s", exc)` — it must NEVER change `_analyze_market`'s control flow or raise. Uses `self.redis_ops.hash_set(system_metrics_llm_cost_per_decision(), {...})` (+ optional `hash_increment` for the `decisions` counter). Note: `_build_market_context` already passes `self._social_search` is NOT needed there — only `analyze_with_tools` consumes `social_search`.
  - `_build_market_context` (line 178) is already a method `(self, market_id) -> dict` — it is **already a passable callable**. Pass it directly as `context_reader=self._build_market_context`. No signature change required; the AC's "refactored into a reusable callable" is satisfied by passing the bound method so the tool (`execute_tool` → `get_market_context`) and the prompt share ONE context source. Do not duplicate the Redis reads inside the tool.
- **`src/config/schema.py`** — in `NarrativeAgentConfig` (line 243), add two fields after `narrative_min_trades_for_activation` (line 254):
  ```python
  rag_enabled: bool = True        # AGT-08: ≤ rag_max_turns tool-use loop; False = single-shot analyze_sentiment
  rag_max_turns: int = 3          # AGT-08: bounded loop ceiling (≤3x one call vs narrative $1/day cap)
  ```
- **`config/defaults.yaml`** — in the `narrative_agent:` block (line 146), add after `narrative_min_trades_for_activation` (line 154):
  ```yaml
  rag_enabled: true                        # AGT-08: bounded tool-use loop (false = single-shot)
  rag_max_turns: 3                         # AGT-08: max LLM turns per decision (≤3x cost vs $1/day cap)
  ```
- **`tests/unit/test_narrative_sentiment.py`** — the `_config(**overrides)` fixtures (lines 118, 209) build `NarrativeAgentConfig(**defaults)` WITHOUT the two new fields; the dataclass defaults keep them valid, so existing tests stay green untouched. **Add one explicit regression test** in `TestAnalyzeSentiment` asserting the single-shot path is taken when `rag_enabled=False` (e.g. construct the config with `rag_enabled=False`, confirm `analyze_sentiment` still returns the same `BIAS_YES/0.72/SOURCE_LLM` signal). This is the "single-shot path stays exercised" guard called out in the risk flags. Do not migrate or restructure the file.

## Files to create
- **`src/narrative/rag.py`** — the bounded tool-use loop. Single public function `analyze_with_tools` (interface below). Imports `OpenRouterWrapper`, `NarrativeAgentConfig`, `NarrativeSignal`, `SOURCE_LLM`; `from narrative.tools import build_tool_definitions, execute_tool` (233a); `from narrative.sentiment import _parse_llm_response, _neutral_signal, _SYSTEM_PROMPT, _build_user_prompt` (reused verbatim — no new parse/neutral logic). Module-level `logger = logging.getLogger("polyscalper.narrative.rag")`. **No `requests` import.** Optionally export from `src/narrative/__init__.py` (`analyze_with_tools`) for symmetry with `analyze_sentiment`.
- **`tests/unit/test_narrative_rag.py`** — drives a stubbed `OpenRouterWrapper.complete_with_tools` (a `MagicMock` with `.side_effect` = a scripted list) through every branch of the neutral-fallback matrix plus the happy tool→final path; asserts the frozen 7-field schema and summed cost. Uses `StubSocialSearch()` and a fake `context_reader = lambda mid: {"odds": "0.55", ...}`.

## New interfaces
```python
# src/narrative/rag.py
import logging
import time
from typing import Any, Callable

from config.schema import NarrativeAgentConfig
from contracts.narrative_signal import NarrativeSignal, SOURCE_LLM
from narrative.sentiment import (
    _SYSTEM_PROMPT,
    _build_user_prompt,
    _neutral_signal,
    _parse_llm_response,
)
from narrative.social_search import SocialSearchInterface
from narrative.tools import build_tool_definitions, execute_tool
from openrouter.wrapper import OpenRouterWrapper
from contracts.narrative_signal import SOURCE_FALLBACK
from utils.time import now_timestamp, elapsed_ms

logger = logging.getLogger("polyscalper.narrative.rag")


def analyze_with_tools(
    market_id: str,
    *,
    wrapper: OpenRouterWrapper,
    config: NarrativeAgentConfig,
    social_search: SocialSearchInterface,
    context_reader: Callable[[str], dict],
) -> tuple[NarrativeSignal, float]:
    """Bounded (≤ config.rag_max_turns) tool-use loop → (signal, total_cost_usd).

    Per turn:
      1. latency-budget check (config.max_analysis_latency_ms) → neutral if over;
      2. msg, cost, from_fb = wrapper.complete_with_tools(
             "sentiment", messages, tools=build_tool_definitions(),
             max_tokens=config.sentiment_max_tokens,
             temperature=config.sentiment_temperature,
             decision_id=decision_id, feature="narrative");
         total_cost += cost;
      3. if from_fb or msg is None → neutral (cap/timeout/error, all mid-loop);
      4. append msg; if msg["tool_calls"]: for each call execute_tool(...) and
         append {"role":"tool","tool_call_id":..,"name":..,"content":..}; continue;
      5. else parse msg["content"] via _parse_llm_response → final NarrativeSignal.
    Turn-limit exhausted with no final answer → neutral.

    FAILURE-SAFE: every non-final exit returns _neutral_signal(...); the function
    NEVER raises. Mirrors analyze_sentiment: captures ONE `now = now_timestamp()`,
    mints decision_id = f"narrative:{market_id}:{int(now*1000)}", stamps that same
    `now` onto EVERY returned signal.timestamp (id stays byte-reconstructable).
    """
```

**Loop construction (the reviewer's focus — get all 4 neutral branches right).** Capture `start = time.time()` and `now = now_timestamp()` at the top; `decision_id = f"narrative:{market_id}:{int(now*1000)}"`; `total_cost = 0.0`. Seed `messages = [{"role":"system","content":_SYSTEM_PROMPT}, {"role":"user","content":_build_user_prompt(market_id, context_reader(market_id))}]` and `tools = build_tool_definitions()`. Then:

```python
for _turn in range(config.rag_max_turns):
    if elapsed_ms(start) > config.max_analysis_latency_ms:                 # (B) timeout
        return _neutral_signal(market_id, SOURCE_FALLBACK, True,
                               f"latency {elapsed_ms(start):.0f}ms", timestamp=now), total_cost
    msg, cost, from_fb = wrapper.complete_with_tools(
        "sentiment", messages, tools,
        max_tokens=config.sentiment_max_tokens,
        temperature=config.sentiment_temperature,
        decision_id=decision_id, feature="narrative",
    )
    total_cost += cost
    if from_fb or msg is None:                                            # (A) cap / unreachable
        return _neutral_signal(market_id, SOURCE_FALLBACK, True,
                               "openrouter_fallback", timestamp=now), total_cost
    messages.append(msg)
    tool_calls = msg.get("tool_calls") or []
    if tool_calls:
        for call in tool_calls:
            result = execute_tool(
                call["function"]["name"],
                _parse_arguments(call["function"]["arguments"]),
                social_search=social_search,
                context_reader=context_reader,
                market_id=market_id,
            )
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "name": call["function"]["name"], "content": result})
        continue
    bias, confidence = _parse_llm_response(msg.get("content"))            # (D) parse → may be neutral, NOT fallback
    return NarrativeSignal(
        market_id=market_id, bias=bias, confidence=confidence, timestamp=now,
        source=SOURCE_LLM, from_fallback=False,
        summary=(msg.get("content") or "").strip()[:200],
    ), total_cost
return _neutral_signal(market_id, SOURCE_FALLBACK, True,                  # (C) turn-limit exhausted
                       "rag_turn_limit", timestamp=now), total_cost
```

Notes that matter for correctness:
- **Branch (D) parse-failure is NOT a fallback.** When the final answer is garbage, `_parse_llm_response` already returns `(BIAS_NEUTRAL, 0.0)` and the signal keeps `source=SOURCE_LLM, from_fallback=False` — identical to `analyze_sentiment`'s `test_malformed_response_returns_neutral_bias` behaviour. The acceptance phrase "parse-failure returns `_neutral_signal`" means the **outcome is neutral**; do NOT special-case it into a `SOURCE_FALLBACK` signal, or you diverge from the frozen single-shot construction site. (If the implementer reads the AC literally as "call `_neutral_signal`", reconcile at checkpoint — the single-shot path does NOT call `_neutral_signal` on a malformed-but-present response, it builds an `SOURCE_LLM` neutral. Match the single-shot site; that is the frozen schema the reviewer diffs.)
- **Frozen 7-field construction (AC #3):** the final-answer `NarrativeSignal(...)` above is field-for-field identical to `sentiment.analyze_sentiment` lines 174–182 (`market_id, bias, confidence, timestamp=now, source=SOURCE_LLM, from_fallback=False, summary=content.strip()[:200]`). The reviewer diffs these two sites — keep them in lockstep.
- **`complete_with_tools` return contract (233a):** `(assistant_message_dict | None, cost_usd, from_fallback)`. On cap/timeout/non-retryable error → `(None, 0.0, True)` (mirrors `complete()`'s `is_at_cap()` short-circuit at `wrapper.py:76`). The cap is therefore enforced by the wrapper BEFORE every turn — 233b does not add its own cap logic (D — inherited).
- **Argument parsing:** `tool_calls[i]["function"]["arguments"]` is a JSON string per OpenAI/OpenRouter convention; add a tiny private `_parse_arguments(raw) -> dict` that `json.loads` with a `{}` fallback on `(TypeError, ValueError, json.JSONDecodeError)`. Keep this trivial and local; do NOT leak `tool_calls` schema knowledge into the agent or `sentiment.py` (SDK-isolation risk flag).

```python
# src/agents/narrative_agent.py  (cost-metric helper — Story 227 best-effort pattern)
def _write_cost_per_decision(self, market_id: str, cost_usd: float,
                             signal: NarrativeSignal) -> None:
    """Best-effort write to system:metrics:llm_cost_per_decision (hash).

    Failure-isolated (Story 227): swallow every exception so the narrative path
    is never broken by instrumentation. NEVER raises, NEVER changes control flow.
    """
    try:
        self.redis_ops.hash_set(system_metrics_llm_cost_per_decision(), {
            "last_cost_usd": f"{cost_usd:.6f}",
            "last_market_id": market_id,
            "last_bias": signal.bias,
            "ts": repr(now_timestamp()),
        })
        self.redis_ops.hash_increment(system_metrics_llm_cost_per_decision(), "decisions", 1)
    except Exception as exc:  # noqa: BLE001 — instrumentation must not break narrative
        logger.warning("cost_per_decision write failed (swallowed): %s", exc)
```
*(`system_metrics_llm_cost_per_decision()` and its `KEY_REGISTRY` hash entry ship in 233a — confirm present. Final field set is a 233a/checkpoint decision; the template brief states `{last_cost_usd, last_market_id, last_turns, decisions, cumulative_usd, ts}`. Match whatever 233a registered; the above is the minimal failure-isolated write.)*

## Test plan
Run with `make test` (Polymarket brief). New file `tests/unit/test_narrative_rag.py`:

| AC | Test | Assertion |
|---|---|---|
| #1, #7a | `test_tool_turn_then_final_answer` | Scripted `complete_with_tools.side_effect = [ (tool_msg, 0.001, False), (final_msg, 0.002, False) ]` where `tool_msg` has `tool_calls=[{"id":"c1","function":{"name":"get_market_context","arguments":"{}"}}]` and `final_msg` has `content="BIAS:YES CONFIDENCE:0.72"`. Assert: signal `bias==BIAS_YES`, `confidence==0.72`, `source==SOURCE_LLM`, `from_fallback is False`; `complete_with_tools` called twice; the second call's `messages` arg contains a `{"role":"tool",...}` entry (tool result fed back). Use a `context_reader` spy to assert it was invoked (shared source). |
| #2, #7b | `test_max_turns_exhaustion_returns_neutral` | Every scripted turn returns a `tool_calls` message (never a final answer). With `rag_max_turns=3`, assert ≤3 wrapper calls and final signal is neutral (`bias==BIAS_NEUTRAL`, `from_fallback is True`, `summary=="rag_turn_limit"` or your chosen marker), `source==SOURCE_FALLBACK`. |
| #2, #7c | `test_cap_mid_loop_returns_neutral` | First (or second) scripted turn returns `(None, 0.0, True)` (wrapper cap short-circuit). Assert neutral fallback, `from_fallback is True`, and no further wrapper calls after the cap turn. |
| #2, #7d | `test_timeout_returns_neutral` | Set `max_analysis_latency_ms=1`; make `complete_with_tools.side_effect` a fn that `time.sleep(0.01)` then returns a tool-call message, forcing the next-turn budget check to trip. Assert neutral, `from_fallback is True`, `"latency" in signal.summary`. |
| #2 | `test_parse_failure_outcome_is_neutral` | Final `content="totally unparseable prose"`. Assert `bias==BIAS_NEUTRAL`, `confidence==0.0`, **`source==SOURCE_LLM` and `from_fallback is False`** (matches single-shot malformed behaviour — the frozen schema). |
| #3, #7e | `test_output_schema_identical_to_single_shot` | Run `analyze_with_tools` (final answer, no tool turn) and `analyze_sentiment` with the same stubbed content; assert the two `NarrativeSignal`s are field-equal on all 7 fields except `timestamp` (each captures its own `now`). Confirms the frozen 7-field construction site. |
| #7f | `test_returned_cost_is_sum_of_per_turn_costs` | Scripted costs `[0.001 (tool), 0.002 (final)]`; assert returned `cost == pytest.approx(0.003)`. Add a cap-path variant where the cap turn contributes `0.0`. |
| LSP | `test_never_raises_on_wrapper_exception` | Make `complete_with_tools.side_effect = RuntimeError(...)`. **Decision point:** the loop spec assumes `complete_with_tools` honours the 233a contract (returns `(None,0,True)` rather than raising). If the implementer wants belt-and-suspenders, wrap the call in `try/except` → neutral; otherwise document that the wrapper never raises and skip. Pick one and test it. |

Agent-level (extend `test_narrative_sentiment.py` or a small agent test):
- **`test_rag_enabled_false_uses_single_shot`** — construct `NarrativeAgentConfig(rag_enabled=False, ...)`, drive `_analyze_market` (or `analyze_sentiment` directly), assert single-shot signal unchanged. Guards the retained fallback path (risk flag: merging flips live to multi-turn).
- **`test_cost_metric_write_is_failure_isolated`** — make `redis_ops.hash_set` raise; assert `_analyze_market` still completes and writes the narrative signal (cost-write swallowed).

Existing **`test_narrative_sentiment.py`** (all `TestParseLLMResponse`, `TestAnalyzeSentiment`, `TestDecisionIdCorrelation`) and **`test_narrative_signal.py`** stay green untouched — the new config fields have defaults, and the single-shot path is unchanged behind `rag_enabled=False`.

`make lint` clean. (Frontend unaffected — no `npm run test:ui`.)

## Out of scope
- **`complete_with_tools`, `tools.py`, `system_metrics_llm_cost_per_decision()`** — all owned by 233a. Do not add, modify, or re-implement them. 233b only *calls* them.
- **`NarrativeSignal` (`src/contracts/narrative_signal.py`) and `write_narrative_signal`/`read_narrative_signal` (`signal_writer.py`)** — frozen by AC #3. No field add, no serialization change.
- **`sentiment.py`** — reused verbatim. Do NOT add new parse/neutral logic; import `_parse_llm_response`, `_neutral_signal`, `_SYSTEM_PROMPT`, `_build_user_prompt`. (`analyze_sentiment` itself is untouched.)
- **Real X/Reddit adapters** — `fetch_news` ships against `StubSocialSearch` (returns `[]`, SPEC-005 AC-04, post-MVP). The loop exercises tool-use end-to-end; `fetch_news` yields no production signal. Ship-with-stub is the default checkpoint decision — confirm, don't build adapters here.
- **Critical path** — narrative stays strictly async (`_run_loop`, `loop_interval_sec`); never block Data→TA→Risk→Executor.
- **Spend-cap mechanics** — the cap is inherited via the 233a wrapper's `is_at_cap()` guard. 233b adds no new cap logic; it only confirms `rag_max_turns=3` (≤3× a single call against the narrative $1.00/day budget) is acceptable at checkpoint (acceptance requires the cap be enforced, not that a decision cost ≤ one call).
- **SDK isolation** — `rag.py` must not import `requests` and must not parse `tool_calls` JSON beyond the trivial local `_parse_arguments` helper; all HTTP/tool-call extraction lives in `src/openrouter/*` (233a).

## Definition of done
- `make test` green: new `tests/unit/test_narrative_rag.py` covers every neutral-fallback branch (cap, timeout, turn-limit, parse), the tool→final happy path, schema-identity vs single-shot, and summed cost; agent tests cover `rag_enabled=False` single-shot and failure-isolated cost write.
- Existing `test_narrative_sentiment.py` and `test_narrative_signal.py` pass unchanged (single-shot path intact behind `rag_enabled=False`).
- `make lint` clean.
- All 7 acceptance criteria met: bounded `analyze_with_tools` loop in `src/narrative/rag.py`; 4-branch neutral-fallback matrix; frozen 7-field `NarrativeSignal` (diffed against `analyze_sentiment`); `_analyze_market` branches on `rag_enabled` with `_build_market_context` passed as `context_reader`; `system:metrics:llm_cost_per_decision` written via Story 227's best-effort pattern; `rag_enabled`/`rag_max_turns` added to `NarrativeAgentConfig` + `config/defaults.yaml`.
- **Checkpoint confirmations (do not merge without):** (1) 233a is landed and its three primitives are present; (2) `rag_enabled` defaulting to `true` flips live narrative to multi-turn on first deploy — confirm intended; (3) `rag_max_turns=3` acceptable against the narrative $1.00/day cap; (4) ship-with-`StubSocialSearch` `fetch_news` is intended, not a gap.
- **Docs (per `/finish`):** append `analyze_with_tools` + the `rag_enabled`/`rag_max_turns` flags to `memory/interfaces.md`; add `system:metrics:llm_cost_per_decision` to CLAUDE.md's Polymarket Redis schema if 233a did not already; DOC-004 implementation-log entry; DOC-009 lesson if the loop/budget interaction surfaces anything new.
