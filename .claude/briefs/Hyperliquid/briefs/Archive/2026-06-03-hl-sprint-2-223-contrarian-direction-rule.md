# Brief: Position-direction reflection rule — raise threshold when signal contradicts open position (Story 223 / AGT-06)
**Spec:** HL Sprint 2 — Story 223 (AGT-06)  **Track:** HL  **Date:** 2026-06-03

## Acceptance criteria
- HLTAAgent reads hl:executor:positions at cycle start
- If candidate signal contradicts open position direction, threshold = base + contrarian_signal_delta (default 0.05)
- Suppressed contrarian signals logged with delta
- Adds an integration test that exercises both directions

## SOLID mapping
Not exempt — this brief adds a real config field (`contrarian_signal_delta` on `RiskConfig`) and a new Redis read inside an agent. No SDK imports, no `isinstance`/venue switches, no new fat Protocol; the change consumes an existing JSON contract and threads one extra float through the existing per-symbol threshold computation.

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | New private helper `_read_open_position_side(symbol) -> str \| None` does exactly one thing: read+parse `hl:executor:positions` and return the open side string for that symbol. Threshold math stays a separate pure step. Publication/gate logic is untouched. | `src/agents/hl_ta_agent.py` |
| O — OCP | The contrarian rule is added by composing an existing per-symbol threshold value (the Story 213 feedback threshold) with a new bump — no existing strategy class, gate, or publish path is modified. New behavior is opt-in via config default; setting `contrarian_signal_delta=0.0` disables it without code change. | `src/agents/hl_ta_agent.py`, `src/config/schema.py` |
| L — LSP | No new subtype or substitution surface introduced; `Signal` and the strategy hierarchy are unchanged. The helper returns the same `str \| None` contract as the existing fail-safe `_read_feedback_threshold` (base on missing/malformed data). | n/a — no new type |
| I — ISP | No new interface/Protocol. The agent reads the existing `hl:executor:positions` string contract via the existing `redis_ops.string_get` + `hl_executor_positions()` helper — no broad new abstraction is forced on any consumer. | `src/redis_layer/keys.py` (existing `hl_executor_positions`) |
| D — DIP | The agent depends on `RedisOperations` + the `hl_executor_positions()` key helper (already injected via `self.redis_ops`), not on any executor type or SDK. Config flows from the `GlobalConfig.risk` dataclass (`self.config.risk.contrarian_signal_delta`), not a hardcoded literal. | `src/agents/hl_ta_agent.py`, `src/config/schema.py` |

## Architecture layer map
Dependency arrows point inward (agent → config dataclass + redis key helper; never the reverse). No transport/adapter files touched.

| File | Layer | Depends on |
|---|---|---|
| `src/config/schema.py` (`RiskConfig.contrarian_signal_delta`) | config (domain-adjacent dataclass) | nothing (stdlib dataclass) |
| `src/agents/hl_ta_agent.py` (`HLTAAgent`) | agent | `config.schema.GlobalConfig`, `redis_layer.keys.hl_executor_positions`, `redis_layer.operations.RedisOperations` (all existing) |
| `tests/unit/test_hl_ta_agent.py` | test | `HLTAAgent`, fakeredis `RedisClient`/`RedisOperations` |

## Files to modify
- `src/config/schema.py` — add `contrarian_signal_delta: float = 0.05` to the `RiskConfig` dataclass, immediately after the Story 213 feedback fields (`risk_feedback_threshold_delta` at line 17, `risk_feedback_threshold_cap` at line 18; insert before `drawdown_circuit_breaker` at line 19). Add a one-line comment: `# Story 223 (AGT-06): when a candidate signal contradicts the open position direction for that symbol, TA raises its effective confidence threshold by this delta before the confidence gate.`
- `src/agents/hl_ta_agent.py`:
  - Extend the import on line 20 to also import the existing helper: `from redis_layer.keys import hl_executor_positions, hl_features, hl_risk_feedback`.
  - Add a new private helper `_read_open_position_side(self, symbol: str) -> str | None` (place it directly after `_read_feedback_threshold`, ~line 172). It reads `self.redis_ops.string_get(hl_executor_positions())`, `json.loads` it, looks up `positions.get(symbol)`, and returns the upper-cased `side` string (`"LONG"`/`"SHORT"`) or `None`. Fail-safe: missing key / empty / `json.JSONDecodeError` / missing-symbol / missing-`side` → `None` (no contrarian bump). Match the defensive style of `_read_feedback_threshold` (wrap parse in try/except, return `None` on any failure). Reading once per symbol per cycle (not once per strategy) satisfies "reads at cycle start".
  - In `run_cycle()` (~line 144–145), after computing the feedback `threshold`, also resolve the open side once: `open_side = self._read_open_position_side(symbol)`, and pass it into `_evaluate_strategies(symbol, features, threshold, open_side)`.
  - Change `_evaluate_strategies` signature (line 174) to `(self, symbol, features, threshold, open_side: str | None)`.
  - Inside the per-strategy loop, BEFORE the existing confidence gate at line 204, compute the **effective threshold** for this candidate: if `open_side is not None` and `signal.side.value != open_side` (candidate contradicts the open position), `effective_threshold = max(threshold, base + self.config.risk.contrarian_signal_delta)`; else `effective_threshold = threshold`. Here `base = self.config.risk.min_confidence_threshold` (read once at top of `_evaluate_strategies`). Then change the gate to `if signal.confidence < effective_threshold:` and, when it suppresses a **contrarian** candidate (i.e. the bump was applied AND the signal was dropped), log at INFO before `continue`: `"Contrarian signal suppressed: symbol=%s setup=%s side=%s confidence=%.2f open_side=%s effective_threshold=%.2f contrarian_delta=%.2f"` with `signal.symbol, signal.setup_id, signal.side.value, signal.confidence, open_side, effective_threshold, self.config.risk.contrarian_signal_delta`. Non-contrarian drops keep the existing silent `continue` (do not add noise).

### Threshold-stacking rule (LOCK THIS — interaction with Story 213)
The contrarian delta and the Story 213 feedback delta **do NOT stack additively**. The effective gate is:

```
effective_threshold = max(feedback_threshold, base + contrarian_signal_delta)   # when candidate contradicts open side
effective_threshold = feedback_threshold                                        # otherwise
```

where `feedback_threshold` is exactly what `_read_feedback_threshold(symbol)` already returns (itself `base` or `base + risk_feedback_threshold_delta`, capped). Rationale: both deltas express the same "be more selective right now" intent; taking the `max` keeps the gate bounded and predictable (never `base + feedback_delta + contrarian_delta`), avoids an unbounded creep when a rejection and a contrarian condition coincide, and means the contrarian rule alone yields exactly `base + contrarian_signal_delta` (matches the acceptance-criteria wording "threshold = base + contrarian_signal_delta"). Implement via `max(...)`; do not add the deltas.

## Files to create
- None (no new source modules; no new key helper — `hl_executor_positions()` already exists). Test additions go into the existing `tests/unit/test_hl_ta_agent.py`.

## New interfaces
**This brief:** None. No new public function, agent, adapter, Redis key, or endpoint. `contrarian_signal_delta` is a new *field* on the existing `RiskConfig` dataclass (config surface, not a public interface entry) — note it in interfaces.md under the `config/schema.py` section only if the registry tracks individual RiskConfig fields (it currently lists the dataclass, not each field) → treat as a documentation note, not a new interface.

**Cross-story dependency (introduced by Story 221, NOT by this brief):**
```text
hl:executor:paused  (string; "1" = paused; TTL = seconds to next 00:00 UTC)
  helper: hl_executor_paused() -> "hl:executor:paused"   # added in keys.py by Story 221
  registry: "hl:executor:paused": "string"               # added in KEY_REGISTRY by Story 221
  WRITER = HLExecutorAgent ; READER = HLRiskAgent
```
Story 223 neither reads nor writes `hl:executor:paused`. It is listed here only because the schema audit must account for it across the sprint and Story 221 ships before 223 (see Pre-conditions). The TA agent's only new read is the **existing** `hl:executor:positions`.

Existing data contract consumed by Story 223 (already in `src/`, schema-audited — see Pre-conditions): `hl:executor:positions` is a JSON object `{"<SYMBOL>": {"side": "LONG"|"SHORT", "size": <float>, "entry_px": <float>}, ...}` written by `HLExecutorAgent._publish_state()`. Story 223 reads `positions[symbol]["side"]`.

## Implementation order
Bottom-up; each step independently testable:
1. **Config field** — add `contrarian_signal_delta: float = 0.05` to `RiskConfig` (`src/config/schema.py`). Verify `load_config()` picks it up (dataclass default; no YAML change required). Independently checkable: construct `GlobalConfig` in a REPL/test and read `.risk.contrarian_signal_delta == 0.05`.
2. **Position-side reader** — add `HLTAAgent._read_open_position_side(symbol)` and its fail-safe paths. Unit-testable in isolation by seeding `hl:executor:positions` in fakeredis and asserting the returned side / `None`.
3. **Threshold composition + gate + logging** — thread `open_side` through `run_cycle` → `_evaluate_strategies`, compute `effective_threshold` via the `max(...)` rule, swap the gate to `effective_threshold`, and add the contrarian-suppression INFO log. Covered by the integration test below.

## Test plan
Track = HL. Command: **`make test-hl`** (never raw pytest — Makefile sets `PYTHONPATH=src`). All tests in the existing parallel tree `tests/unit/test_hl_ta_agent.py` (do not migrate to co-located).

Use the existing module helpers (`_hl_config()`, `_risk_config()` where applicable, `_strategy_config()`), fakeredis `FakeServer` + `RedisClient`/`RedisOperations`. Build the agent with a `GlobalConfig` whose `risk.min_confidence_threshold` and `risk.contrarian_signal_delta` are known (e.g. base=0.58, contrarian_delta=0.05 → contrarian gate = 0.63). Drive strategies by seeding `hl:features:{symbol}:latest` so a strategy fires with a controllable confidence (set the relevant strategy's `confidence` via `_strategy_config()` so the candidate lands just under / at / above the contrarian gate), and seed `hl:executor:positions` via `string_set(hl_executor_positions(), json.dumps({...}))`. Ensure `system:data_stale` is fresh ("0") and `updated_ts_ms` strictly increases between cycles so change-detection does not short-circuit.

Required cases (the AC's "both directions" integration test — single test or a small parametrized cluster):
- **(a) Contradiction, just under the bumped gate → suppressed + logged.** Open `BTC` LONG; candidate SHORT with confidence in `[base, base+contrarian_delta)` (e.g. 0.60 with gate 0.63). Assert: nothing published to `hl:signals:BTC` (stream length unchanged / empty), and an INFO record matching the contrarian-suppression message (assert via `caplog` on logger `polyscalper.agents.hl_ta`, containing `contrarian_delta` and the `effective_threshold`). This is the "logged with delta" AC.
- **(b) Agreement at base → published.** Open `BTC` LONG; candidate LONG at exactly `base` (0.58). Assert one signal published to `hl:signals:BTC` (no contrarian bump because side matches; passes the normal gate).
- **(c) Contradiction but confident enough → published.** Open `BTC` LONG; candidate SHORT with confidence `>= base+contrarian_delta` (e.g. 0.65 with gate 0.63). Assert the signal IS published (bump applied but cleared) — proves the rule raises, not hard-blocks.
- **(d) Mirror direction (both directions per AC).** Repeat (a) with the sides flipped: open `BTC` SHORT, candidate LONG just under the bumped gate → suppressed + logged. Confirms the rule is symmetric.
- **(e) No open position → no bump (regression guard).** `hl:executor:positions` absent or `{}`; candidate at `base` (0.58, below the contrarian gate but at the plain gate) → published, proving `_read_open_position_side` returns `None` and the gate stays at the feedback threshold.
- **(f) Stacking guard (interaction with Story 213).** Seed a recent `hl:risk:feedback:BTC` rejection (within 60s) AND an open contradicting position; candidate confidence between `base` and `max(base+feedback_delta, base+contrarian_delta)`. Assert the effective gate equals the `max(...)` (NOT `base + feedback_delta + contrarian_delta`) — e.g. with feedback_delta=0.02, contrarian_delta=0.05, base=0.58: gate must be 0.63, so a 0.62 candidate is suppressed and a 0.63 candidate publishes; explicitly assert a candidate at 0.64 (which would be below an additive 0.65 gate) still publishes.

No e2e/integration-pipeline run needed — change is confined to one agent + one config field; `make test-hl` is the evidence gate.

## Documentation updates
- `memory/interfaces.md`: **append on `/finish`** a dated note under the `config/schema.py` section recording `RiskConfig.contrarian_signal_delta=0.05` (Story 223 / AGT-06). No new Redis key/stream/endpoint contract is introduced by THIS story, so there is no new key line to append — but per the interface-registry rule, if Story 221 has not yet landed its `hl_executor_paused()` line, that remains 221's responsibility, not 223's. (Restating the standing rule: any new public Redis key contract must be appended to `memory/interfaces.md` with an ISO date stamp on `/finish` — here that obligation belongs to Story 221's `hl:executor:paused`, not to 223.)
- `Docs/DOC-004-Development_Plan.md`: implementation-log entry on `/finish` (Story 223 — contrarian-direction threshold rule; note the `max(...)` non-stacking decision vs Story 213).
- `Docs/DOC-009-Lessons_Learned.md`: only if the `max(feedback, contrarian)` non-stacking decision proves a genuinely reusable lesson; otherwise skip.
- `Docs/DOC-010-Snag_List.md`: add an item only if implementation surfaces the config-dict drift biting a sibling story; otherwise N/A for 223 (223 touches the `RiskConfig` dataclass, not the HL risk-config dict — see Pre-conditions).

## Do not touch
- HITL approval gates — explicitly OUT (deferred by the sprint). Do not add any human-in-the-loop confirmation step.
- `src/agents/hl_risk_agent.py`, `src/agents/hl_executor_agent.py` — owned by Stories 221/222; 223 only *reads* the executor-written `hl:executor:positions` string. Do not alter how positions are written.
- The HL risk-config dict and its two copies (`src/risk/hl_default_risk_config.py`, the inline `_DEFAULT_RISK_CONFIG` in `scripts/run_hl.py`) — Story 223's config lives in the `RiskConfig` *dataclass* (`src/config/schema.py`), NOT the risk-config dict. Do not add `contrarian_signal_delta` to the dict.
- `hl:executor:paused` (Story 221's key) — do not create, read, or write it in 223.
- The Story 212 winner-selection / suppression path (`_select_top_signal` and its existing suppression log) — leave intact; the contrarian gate runs strictly *before* signals are collected into `fired`, so a contradicting candidate is dropped before prioritization (never published, never logged as a Story 212 suppression).
- No SDK imports outside `src/venues/*/`, `src/redis_layer/`, or `src/llm/adapters/`.
- No mixing of HL and Polymarket types outside `src/domain/`. (HL track: import from `src/domain/`, never `src/contracts/`; use `Side.LONG`/`Side.SHORT`, no BUY/SELL.)

## Pre-conditions / notes
**(a) Cross-story sequence — 221 → 222 → 223 (this story is LAST).** Stories 221 and 222 both edit `hl_risk_agent.py` and the HL risk-config dict; 223 edits a *different* surface (`hl_ta_agent.py` + the `RiskConfig` dataclass). Implement in the order 221 → 222 → 223 to avoid merge churn on the shared files. 223 has no hard code dependency on 221/222 landing first (it touches disjoint files), but follow the sequence so the sprint's shared-file edits serialize cleanly.

**(b) Config-dict drift (load-bearing for the sprint, informational for 223).** The HL risk config exists in TWO copies that must stay in sync: the canonical `DEFAULT_HL_RISK_CONFIG` in `src/risk/hl_default_risk_config.py` AND the inline `_DEFAULT_RISK_CONFIG` (~line 25) in `scripts/run_hl.py` (NOT imported from the canonical module). Stories 221 (`session_drawdown_pause_pct`) and 222 (`position_size_anomaly_multiplier`, `position_size_anomaly_window`) MUST add their keys in BOTH places. **Story 223 is exempt from this drift**: `contrarian_signal_delta` is a TA threshold and lives on the `GlobalConfig.RiskConfig` *dataclass* (`src/config/schema.py`), read as `self.config.risk.contrarian_signal_delta` — the same place the existing `risk_feedback_threshold_delta`/`_cap` live. Do not touch the risk-config dict for 223.

**(c) `hl:executor:paused` namespace divergence (Story 221 — recorded here for sprint coherence).** The Notion spec literally writes `executor:paused`, but every HL key is `hl:`-namespaced and both writer (HLExecutorAgent) and reader (HLRiskAgent) are HL-track, so the sprint standardizes on **`hl:executor:paused`** (helper `hl_executor_paused()`, registry `"hl:executor:paused": "string"`, added by Story 221). Story 223 does not use this key; the divergence is noted so the schema audit is coherent across all three briefs.

**(d) Load-bearing definitions pinned for THIS story:**
  - **`hl:executor:positions` JSON shape (verified in `src/`).** `HLExecutorAgent._publish_state()` (src/agents/hl_executor_agent.py ~line 353) writes `json.dumps({sym: {"side": pos.side.value, "size": pos.size, "entry_px": pos.entry_px}})`. `pos.side` is `Side` (`Side(str, Enum)`, `LONG="LONG"`/`SHORT="SHORT"`), so `pos.side.value` is the string `"LONG"`/`"SHORT"`. Therefore `_read_open_position_side` compares against `signal.side.value` (also `"LONG"`/`"SHORT"` — `Signal.side: Side` per `src/strategy/base.py`). **Contradiction = `signal.side.value != positions[symbol]["side"]`** (both upper-case strings). The key is `hl:executor:positions` (string) and is **shared, not per-symbol** — one JSON dict keyed by symbol; read it once per cycle and index by `symbol`.
  - **Existing gate location (verified).** `src/agents/hl_ta_agent.py` line 204 `if signal.confidence < threshold: continue`. The contrarian bump is computed per-candidate immediately before this line; `run_cycle` resolves `threshold` (feedback) at line 144 and the open side once per symbol. `base = self.config.risk.min_confidence_threshold` (line 158 already reads it inside `_read_feedback_threshold`; read it again locally in `_evaluate_strategies`).
  - **`_read_feedback_threshold` returns the feedback-adjusted threshold (base or base+feedback_delta, capped)**; the contrarian rule composes with it via `max(...)`, NOT addition (see Threshold-stacking rule above). `compute_feedback_threshold(base, delta, cap)` and `FEEDBACK_WINDOW_SEC=60` are confirmed in `src/strategy/feedback.py`.
  - **`Signal` is re-exported from `strategy`** (`src/strategy/base.py`: `symbol: str`, `side: Side`, `confidence: float`, `setup_id: str`, `price: float | None`). The suppression log uses `signal.setup_id` and `signal.side.value` (the AC's "logged with delta" requirement is the `contrarian_delta` + `effective_threshold` fields in the INFO line).

**(e) Schema audit (passed, 2026-06-03).** Every Redis key referenced by this brief is present in `src/redis_layer/keys.py` + `KEY_REGISTRY`: `hl:executor:positions` (line 211/267, string), `hl:features:{symbol}:latest` (162/258, string), `hl:risk:feedback:{symbol}` (201/265, hash), `hl:signals:{symbol}` (187/263, stream). `contrarian_signal_delta` does not yet exist in `src/` and is introduced by this brief on `RiskConfig`. `hl:executor:paused` is introduced by Story 221 (not by 223) and is recorded under New interfaces as a cross-story dependency. No hallucinated keys/columns; no SQLite tables touched.

**(f) Strategy confidences are config-driven** (`trend`=0.65, `mean_reversion`=0.60, `breakout`=0.62 defaults, each overridable via `_strategy_config()["confidence"]`). Tests should set these explicitly so candidates land precisely relative to the base / contrarian gate; do not rely on the defaults landing where a test needs them.
