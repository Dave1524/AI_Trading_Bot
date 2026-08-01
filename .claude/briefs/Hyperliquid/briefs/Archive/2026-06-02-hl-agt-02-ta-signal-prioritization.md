# Brief: HLTAAgent signal prioritization — publish only top-confidence signal per cycle (Story 212 / AGT-02)
**Spec:** Story 212 (AGT-02) — Notion https://www.notion.so/3538d7681ede81fc9c09cfc5a9470927  **Track:** HL  **Date:** 2026-06-02

## Acceptance criteria
- When >1 strategy fires in a cycle, only the highest-confidence signal hits hl:signals:{symbol}
- Suppressed signals logged at INFO level with strategy name + confidence delta
- Tie-breaker: deterministic (e.g. alphabetical strategy name) so behavior is reproducible

## Problem (root cause)
`HLTAAgent._evaluate_strategies(symbol, features)` (`src/agents/hl_ta_agent.py:141-179`) loops over every strategy for the symbol and publishes **each** firing signal independently:

```python
for strategy in strategies:                      # line 149
    signal = strategy.on_bar(features)           # line 151
    if signal is None:
        continue
    ...
    publish_signal(self.redis_ops, signal)       # line 162  ← one xadd PER firing strategy
    logger.debug("Signal: ...", ...)             # line 164  ← debug, not INFO
```

`publish_signal` (`src/strategy/base.py:69-83`) does exactly one `redis_ops.stream_add(hl_signals(signal.symbol), fields, maxlen=1000)` per call. So when 2 or 3 of the per-symbol strategies (`TrendContinuationStrategy`, `MeanReversionStrategy`, `BreakoutStrategy` — built in `_initialize`, `hl_ta_agent.py:104-108`) fire in the same bar, **N entries** land on `hl:signals:{symbol}` in one cycle. Downstream `HLRiskAgent` then consumes all N (via `HLSignalSource.get_signals()`, see `tests/unit/test_hl_ta_agent.py:329-369`) and has no basis to choose between conflicting setups — the "downstream Risk gets confused" symptom in the story.

Fix: within a single cycle for a single symbol, collect all firing signals, rank them, publish **only the winner**, and log each suppressed signal at INFO with strategy name + confidence delta.

### Reconciliation of orchestrator-flagged discrepancies (REAL values, not the stale story)
- **How signals are published today** — VERIFIED: it is a **loop over strategies** (`hl_ta_agent.py:149`), one `publish_signal` → one `stream_add`/`xadd` per firing strategy (`base.py:83`). Not a batched write. So suppression must happen *before* the publish call, by gating which signal reaches `publish_signal`.
- **Confidence field name** — VERIFIED: `Signal.confidence: float` in `[0, 1]` (`src/strategy/base.py:35`). Rank descending by this.
- **Tie-break field (strategy name)** — VERIFIED: the deterministic identifier on the signal is `Signal.setup_id: str` (`src/strategy/base.py:36`; e.g. `"hl_trend_continuation"`, `"hl_mean_reversion"`, `"hl_breakout"`). Use `setup_id` ascending (alphabetical) as the tie-break — it is the per-strategy stable name carried on the signal, and it is the field already published to the stream and asserted in tests (`test_hl_ta_agent.py:180`). (`type(strategy).__name__` is NOT on the signal object and is only used for error logging at `hl_ta_agent.py:176`; do not introduce a parallel name source — `setup_id` is the single source of truth for the tie-break.)
- **Log level for suppressed signals** — Story notes said "debug log"; the ACCEPTANCE CRITERIA say **INFO**. Acceptance WINS: suppressed signals log at `logger.info(...)`. The existing per-signal `logger.debug` at line 164 stays debug for the *winner* (it is a normal published-signal trace), but the suppression lines are INFO.
- **Redis key** — `hl:signals:{symbol}` already exists via `hl_signals(symbol)` (`src/redis_layer/keys.py:185-187`, in `KEY_REGISTRY` at line 254). **No new key.**

## SOLID mapping
Not exempt. Ranking + suppression is one cohesive responsibility and is extracted into a small private helper so the publish path stays thin and the rule is unit-testable in isolation.

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | New private method `_select_top_signal(signals: list[Signal]) -> tuple[Signal, list[Signal]]` owns *only* ranking + tie-break; `_evaluate_strategies` keeps orchestration (collect → select → publish + log). `publish_signal` still owns *only* the Redis write — untouched. | `src/agents/hl_ta_agent.py` |
| O — OCP | Adding a 4th strategy in `_initialize` (`hl_ta_agent.py:104`) needs no change to the selection logic — `_select_top_signal` ranks any-length list by `confidence`/`setup_id`. The ranking key is data-driven, not type-driven. | `src/agents/hl_ta_agent.py` |
| L — LSP | All inputs are `Signal` (`strategy/base.py:17`); every `BaseStrategy.on_bar` returns `Signal | None` (`base.py:56-66`). Selection treats them uniformly — any strategy substitutes for any other. | `src/strategy/base.py` |
| I — ISP | No new Protocol; consumes only the two `Signal` fields it needs (`confidence`, `setup_id`). Does not widen `BaseStrategy` or the publish interface. | `src/strategy/base.py` |
| D — DIP | Selection is pure (operates on `list[Signal]`, no Redis/SDK dependency). The publish still routes through `publish_signal` → `RedisOperations` (no raw `redis`/SDK import added). | `src/agents/hl_ta_agent.py` |

## Architecture layer map

| File | Layer | Depends on |
|---|---|---|
| `src/agents/hl_ta_agent.py` | agent | `strategy` (Signal, publish_signal), `redis_layer` (via RedisOperations), `monitoring.metrics` — all existing imports; no new deps |
| `tests/unit/test_hl_ta_agent.py` | test | `agents.hl_ta_agent`, `strategy.base`, `fakeredis` |

Dependency arrows point inward (agent → strategy/redis_layer); no new outward dependency, no SDK import.

## Files to modify
- `src/agents/hl_ta_agent.py` — refactor `_evaluate_strategies` (currently lines 141-179) so that:
  1. It **collects** all non-None signals into a local `list[Signal]` instead of publishing inside the loop. Keep the existing per-signal enrichment that runs today: set `signal.price = ref_px` (line 159, `ref_px` from line 147) and `self._metrics.increment("signals_total")` (line 156) — apply these to **every** firing signal as it is collected (so the metric still counts all signals that fired, matching current behaviour; only *publication* is gated). Keep the per-strategy `try/except` (lines 150-179) so one bad strategy cannot abort collection.
  2. After the loop: if the collected list is empty → return (no change). If it has exactly 1 signal → publish it (unchanged behaviour) and keep the existing `logger.debug(...)` winner trace. If it has >1 → call the new `_select_top_signal(...)`, publish only the winner via `publish_signal(self.redis_ops, winner)`, emit the winner's existing `logger.debug` trace, and for each suppressed signal emit one `logger.info(...)` line containing the suppressed `setup_id`, the winning `setup_id`, and the confidence delta `winner.confidence - suppressed.confidence`.
  - Add the new private method `_select_top_signal(self, signals: list[Signal]) -> tuple[Signal, list[Signal]]` returning `(winner, suppressed_list)`. Ranking: primary key `confidence` **descending**, tie-break `setup_id` **ascending** (alphabetical), fully deterministic. Implementation note: `sorted(signals, key=lambda s: (-s.confidence, s.setup_id))`; winner = `[0]`, suppressed = `[1:]`. Do NOT mutate the caller's list (sort a copy).
  - `Signal` is already imported (`hl_ta_agent.py:20-26`); no new import needed.

## Files to create
- None. (Tests are added to the existing file below.)

## Tests to extend
- `tests/unit/test_hl_ta_agent.py` — add cases under a new class `TestHLTASignalPrioritization` (mirror the existing `TestHLTAAgent` fixture style: `_redis_client_and_ops()`, `_hl_config(["BTC"])`, `_strategy_config()`, `_sample_features(...)`, `global_config` fixture; inject mocks via `agent._strategies["BTC"] = [...]` exactly as `test_ta_agent_publishes_signal_to_stream` does at lines 155-183). New cases:
  1. `test_only_highest_confidence_published` — three MagicMock strategies whose `on_bar` return `Signal`s with confidences 0.6 / 0.9 / 0.75; assert `ops.stream_len(hl_signals("BTC")) == 1` and the single stream entry's `fields["setup_id"]` is the 0.9 signal's setup_id and `float(fields["confidence"]) == pytest.approx(0.9)`.
  2. `test_tie_break_alphabetical_setup_id` — two signals, equal confidence 0.8, setup_ids `"hl_zzz"` and `"hl_aaa"`; assert exactly one published and its `setup_id == "hl_aaa"` (alphabetically first). Reproducible across runs.
  3. `test_suppressed_signals_logged_at_info` — use `caplog.set_level(logging.INFO, logger="polyscalper.agents.hl_ta")`; two firing signals (0.9 winner, 0.6 suppressed); assert one published, and that an INFO record exists whose message contains the suppressed `setup_id`, the winning `setup_id`, and the delta `0.30` (assert via substring/format you choose in implementation — keep the format stable). Assert the suppression record `levelno == logging.INFO`.
  4. `test_single_signal_unchanged` — one firing strategy; assert `stream_len == 1` and no INFO suppression record emitted (regression guard that single-signal path is untouched). This overlaps with existing `test_ta_agent_publishes_signal_to_stream` (line 155) which must still pass.
  5. `test_no_signals_no_publish` — all strategies return None; assert `stream_len == 0` (guards the empty path; overlaps existing `test_ta_agent_no_features_no_signal` line 92 semantics but exercises the collect-loop directly).
  - Keep all existing tests green: `test_ta_agent_publishes_signal_to_stream` (155), `test_ta_agent_enriches_price_from_features` (185), `test_ta_agent_no_compute_size` (211), `test_ta_agent_multiple_symbols` (244) — the last confirms per-symbol isolation, which selection must preserve (rank within one symbol only).

## New interfaces
Private method only — not a public/registry interface (no `memory/interfaces.md` entry required):

```python
# src/agents/hl_ta_agent.py — inside class HLTAAgent
def _select_top_signal(self, signals: list[Signal]) -> tuple[Signal, list[Signal]]:
    """Return (winner, suppressed). Rank by confidence desc, then setup_id asc (deterministic).
    Precondition: len(signals) >= 1. Does not mutate the input list."""
```

No new Redis key, stream, SQLite table, or REST/WS endpoint. `hl:signals:{symbol}` (`hl_signals`) already exists.

## Implementation order
Bottom-up, each step independently testable:
1. Add the pure `_select_top_signal` helper (sort copy by `(-confidence, setup_id)`). Unit-test ranking + tie-break directly first (TDD: write tests 1 & 2, watch them fail).
2. Refactor `_evaluate_strategies` to collect → select → publish-winner → log-suppressed-at-INFO. Run tests 3, 4, 5.
3. Run full `make test-hl`; confirm the existing 16 cases in `test_hl_ta_agent.py` still pass (esp. multi-symbol isolation and price enrichment).

## Test plan
- unit: `make test-hl` — runs the HL subset including `tests/unit/test_hl_ta_agent.py`. New `TestHLTASignalPrioritization` asserts: single-publish on multi-fire, alphabetical tie-break determinism, INFO-level suppression log with setup names + delta, single/empty-signal regression. Use `fakeredis` (existing `_redis_client_and_ops()` helper, lines 31-36) and `caplog` against logger `"polyscalper.agents.hl_ta"` (defined `hl_ta_agent.py:29`).
- integration: not required — change is internal to one agent's per-cycle publish path. (`tests/integration/test_scenario_hl_stale_flip_approved_signal_executed.py` references the agent but is not impacted by single-winner publication; leave as-is. NOTE: `make test-hl` is scoped to `tests/unit/` (`-k "test_hl"`), so it does NOT run this integration test — it would only run under `make test-slow`/`make test-all`. No new integration coverage is needed for this story.)
- e2e: not required — does not alter the cross-agent contract shape (still `hl:signals:{symbol}` stream entries with the same fields), only reduces the count per cycle to ≤1.

## Documentation updates
- `memory/interfaces.md` — None required (private method, no public-interface change; the existing `agents/ta_agent.py`-style block is for Polymarket and `hl_ta_agent` has no registry entry to amend). If `/finish` wants a note, add a one-line behaviour note under an HL TA heading: "HLTAAgent publishes only the top-confidence signal per cycle; ties broken by setup_id asc [AGT-02/2026-06-02]." — optional.
- `Docs/DOC-004-Development_Plan.md` — implementation-log entry on `/finish` (Story 212 / AGT-02).
- `Docs/DOC-009-Lessons_Learned.md` — only if a genuinely new lesson surfaces (e.g. downstream Risk fan-in behaviour); otherwise skip.
- `Docs/DOC-010-Snag_List.md` — only if this work surfaces/resolves a snag; otherwise skip.

## Do not touch
- `src/strategy/base.py` — `Signal` dataclass and `publish_signal` stay as-is (publish stays a single-responsibility Redis write; do NOT add ranking into `publish_signal`).
- The individual strategy files (`src/strategy/trend.py`, `mean_reversion.py`, `breakout.py`, `regimes.py`) — strategies must still fire independently; selection happens only at the agent's publish point.
- `src/redis_layer/keys.py` — no new key; `hl_signals` already exists.
- `run_cycle` (`hl_ta_agent.py:121-139`) staleness gate, change-detection (`_last_processed_ts`), and per-symbol iteration — unchanged. Selection is scoped to one symbol's signals within one cycle; never rank across symbols.
- No SDK imports outside `src/venues/*/`, `src/redis_layer/`, or `src/llm/adapters/`. No mixing of HL and Polymarket types outside `src/domain/` — this file is HL (uses `domain.types.Side` via `Signal`; must NOT import `contracts`, enforced by `test_track_boundary_hl_ta_agent` at `test_hl_ta_agent.py:405-416`).

## Pre-conditions / notes
- **Sequencing with Story 213 (CRITICAL).** Story 213 ALSO modifies `src/agents/hl_ta_agent.py` (it adds **cycle-start** feedback/threshold reading — e.g. reading adaptive `min_confidence` at the top of `run_cycle`/`_initialize`). **Implement 212 BEFORE 213.** The two touch different points of the cycle and compose cleanly when sequenced:
  - **212 (this brief)** changes the **publication tail** of `_evaluate_strategies` (lines 141-179): how the already-collected signals are ranked and which one is written.
  - **213** changes the **cycle head**: what threshold is read/applied before strategies run.
  - There is no overlap in the lines edited (head vs. tail), so 213 layers on top without conflict. Doing 212 first means 213's threshold adaptation simply filters which signals enter the list that 212 then ranks — order of operations is read-threshold (213) → strategies fire → collect → select-winner (212) → publish.
- **Schema audit (step 5.5): PASS.** The only Redis key referenced is `hl:signals:{symbol}` via `hl_signals(symbol)` — confirmed at `src/redis_layer/keys.py:185-187` and in `KEY_REGISTRY` (`keys.py:254`). No SQLite tables touched. No new contract introduced.
- **Verified source facts (file:line):** publish loop `src/agents/hl_ta_agent.py:149-162`; current debug log `:164`; `_metrics.increment("signals_total")` `:156`; `ref_px` `:147` and `signal.price = ref_px` `:159`; strategies built in `_initialize` `:104-108`; `Signal.confidence` `src/strategy/base.py:35`; `Signal.setup_id` `:36`; `publish_signal` single `stream_add` `:83`; logger name `"polyscalper.agents.hl_ta"` `hl_ta_agent.py:29`; `MetricsEmitter.increment(field, by=1)` `src/monitoring/metrics.py:22`; `Side(str, Enum) LONG/SHORT` `src/domain/types.py:13-17`.
- **No existing prioritization/suppression logic** in `hl_ta_agent.py` (grep confirmed) — this is net-new behaviour, not a modification of an existing rule.
- **Determinism:** `sorted(..., key=lambda s: (-s.confidence, s.setup_id))` is stable and reproducible across runs and Python versions; ties resolve by `setup_id` ascending. This satisfies the "deterministic tie-breaker" acceptance line.
- **Confidence delta sign:** define delta as `winner.confidence - suppressed.confidence` (always ≥ 0). Log it positive (e.g. `delta=0.30`) so INFO lines are human-readable.
- **Test command:** HL track → `make test-hl` (Makefile sets `PYTHONPATH=src`). Never raw `pytest`.
