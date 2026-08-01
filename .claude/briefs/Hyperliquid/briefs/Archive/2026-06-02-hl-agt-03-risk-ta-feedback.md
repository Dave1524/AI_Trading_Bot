# Brief: A2A feedback loop Risk → TA via hl:risk:feedback:{symbol} (Story 213 / AGT-03)
**Spec:** Story 213 (AGT-03) — Notion 3538d7681ede813cb8aefeff2e4676db  **Track:** HL  **Date:** 2026-06-02

## Problem (root cause)
`HLRiskAgent` rejects signals **silently** today. In `src/agents/hl_risk_agent.py::_process_signal`
there are four reject points (pre-trade block @ lines 186–194, daily-loss @ 216–227, position-size
@ 231–233, exposure @ 244–246). Each one calls `self._metrics.increment("rejects_total")` and
`return`s — nothing is written back toward TA. `HLTAAgent` (`src/agents/hl_ta_agent.py`) therefore
keeps emitting the same fixed-confidence signals on every new bar (strategies emit constant
confidence: trend=0.65, mean_reversion=0.60, breakout=0.62), so a symbol that just got rejected on
risk grounds is immediately re-proposed at the identical confidence next cycle. There is **no
confidence gate in HLTAAgent at all** — `_evaluate_strategies` (lines 141–179) publishes whatever a
strategy returns, unconditionally. The result is a tight reject/re-propose churn loop with no
back-pressure.

This story wires a **one-way A2A feedback channel**: on every Risk rejection, Risk writes the
rejection `reason` + the pre-rejection `confidence` + a wall-clock `ts_ms` to a new
`hl:risk:feedback:{symbol}` hash (TTL 300s). `HLTAAgent` reads that hash at cycle start; if a
rejection landed within the last 60s, TA raises its effective confidence threshold by a
config-controlled delta (default +0.02), bounded so it never exceeds
`min_confidence_threshold + 0.10`. Signals below the (possibly raised) threshold are dropped before
`publish_signal`.

**Discrepancies reconciled (story said one thing, real code says another):**
- The story Files list names `src/redis_layer/key_registry.py`. **That file does not exist.** The
  real Redis key registry is `src/redis_layer/keys.py` — a module of helper functions plus a
  `KEY_REGISTRY: dict[str, str]` dict (see `hl_signals` @ keys.py:185-187, `hl_risk_approved` @
  keys.py:190-192, and the `KEY_REGISTRY` literal @ keys.py:216-260). This brief adds the new
  `hl_risk_feedback(symbol)` helper **and** a `KEY_REGISTRY` entry in **`keys.py`**, not
  `key_registry.py`.
- The key `hl:risk:feedback:{symbol}` does **not** exist yet — it is created by this brief
  (Files to create / New interfaces).
- The threshold is **not** hard-coded. The base value is `config.risk.min_confidence_threshold`
  (`src/config/schema.py:13`, default `0.58`, mirrored in `config/defaults.yaml:10`). The +0.02
  nudge delta and the +0.10 cap are **new config fields on `RiskConfig`** (see New interfaces), so
  both are config-driven, not literals in agent code.
- `RedisOperations.hash_set(key, mapping)` takes **no TTL argument** (`operations.py:25`). To get a
  300s TTL on the feedback hash the implementation must call `hash_set(...)` then
  `set_ttl(key, 300)` (`operations.py:227`). Both already exist; no new ops method is needed.

## Acceptance criteria
*(verbatim from the story — do not paraphrase)*
- On every Risk rejection, hl:risk:feedback:{symbol} hash is written with {reason, confidence, ts_ms} (TTL 300s)
- HLTAAgent reads this key at cycle start; if last rejection within 60s, raise confidence threshold by config-controlled delta (default +0.02)
- Bounded: threshold never raised above min_confidence_threshold + 0.10
- Success metric: Risk rejection rate drops by >20% over a 200-trade paper window vs baseline

## Sequencing with Story 212 (HARD constraint)
**Story 212 (AGT-02) ALSO modifies `src/agents/hl_ta_agent.py`** (publication-time signal
prioritization). Implement **213 AFTER 212 merges.** Keep the two changes physically separate:
- 212 owns *which already-fired signal wins at publication time* (prioritization among emitted
  signals).
- 213 owns *a cycle-start feedback read + a confidence-threshold gate applied before publication*.

213's new code must be a distinct, self-contained block: a `_read_feedback_threshold(symbol) ->
float` helper called once per symbol at the **top** of the per-symbol loop in `run_cycle`, plus a
single confidence comparison inside `_evaluate_strategies` that drops sub-threshold signals. Do not
fold the threshold gate into 212's prioritization logic, and do not touch 212's prioritization code
path. If 212 has not landed when implementing 213, stop and flag it — do not re-implement 212.

## SOLID mapping
Not exempt — real mapping below.

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Risk writes feedback in one private method `_write_feedback`; TA reads+derives threshold in one private method `_read_feedback_threshold`; the threshold *math* (clamp to `[base, base+cap]`, apply delta) lives in one pure free function `compute_feedback_threshold(...)` so neither agent owns the arithmetic. | `src/agents/hl_risk_agent.py`, `src/agents/hl_ta_agent.py`, `src/strategy/feedback.py` |
| O — OCP | New behavior is additive: a new reason-tagged write at existing reject points and a new gate at TA cycle start. No existing gate/strategy signature changes. New reject reasons are plain strings; adding one needs no new branch. | `src/strategy/feedback.py` |
| L — LSP | No new subclass/override. `compute_feedback_threshold` is a free function with a total contract (always returns a float in `[base, base+cap]`); both call sites are interchangeable consumers. | `src/strategy/feedback.py` |
| I — ISP | TA depends only on `RedisOperations.string_get`/`hash_get` + the one pure function; Risk depends only on `hash_set`/`set_ttl`. Neither imports the other agent. The feedback contract is a 3-field hash, not a fat object. | `src/agents/hl_ta_agent.py`, `src/agents/hl_risk_agent.py` |
| D — DIP | Both agents depend on the `hl_risk_feedback(symbol)` **keys.py helper** for the key string — never a raw `"hl:risk:feedback:"` literal (DIP: depend on the registry abstraction, not a stringly-typed detail). Redis access goes through the existing `RedisOperations` seam. | `src/redis_layer/keys.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/redis_layer/keys.py` | interface / registry | nothing (pure string template + dict entry) |
| `src/strategy/feedback.py` | domain helper (pure) | nothing (stdlib only) |
| `src/config/schema.py` | config | nothing |
| `config/defaults.yaml` | config | nothing |
| `src/agents/hl_risk_agent.py` | agent | `keys.hl_risk_feedback`, `RedisOperations`, `GlobalConfig.risk` |
| `src/agents/hl_ta_agent.py` | agent | `keys.hl_risk_feedback`, `strategy.feedback.compute_feedback_threshold`, `RedisOperations`, `GlobalConfig.risk` |

Dependency arrows point inward: agents → (keys registry, pure domain helper, config). No SDK
imports introduced. No `contracts` import in either HL agent (track-boundary tests at
`test_hl_ta_agent.py:405` and `test_hl_risk_agent.py:521` stay green).

## Files to modify
- `src/redis_layer/keys.py` — add `hl_risk_feedback(symbol: str) -> str` helper returning
  `f"hl:risk:feedback:{symbol}"` (place it next to the other HL helpers, e.g. after
  `hl_risk_approved` @ line 192). Add `"hl:risk:feedback:{symbol}": "hash"` to the `KEY_REGISTRY`
  dict (after the `"hl:risk_approved:{symbol}"` entry @ line 255).
- `src/config/schema.py` — add two fields to `RiskConfig` (after line 13,
  `min_confidence_threshold`): `risk_feedback_threshold_delta: float = 0.02` and
  `risk_feedback_threshold_cap: float = 0.10`. (Window seconds 60 and TTL 300 are fixed per the
  acceptance criteria; expose them as module constants in `feedback.py` rather than config.)
- `config/defaults.yaml` — under the existing `risk:` block (after line 10), add
  `risk_feedback_threshold_delta: 0.02` and `risk_feedback_threshold_cap: 0.10` with comments.
- `src/agents/hl_risk_agent.py` — (1) import `hl_risk_feedback` in the existing
  `from redis_layer.keys import (...)` block (lines 22-27). (2) Add a private
  `_write_feedback(self, symbol: str, reason: str, confidence: float) -> None` method that does
  `self.redis_ops.hash_set(hl_risk_feedback(symbol), {...})` then
  `self.redis_ops.set_ttl(hl_risk_feedback(symbol), 300)`; fields = `{"reason": reason,
  "confidence": str(confidence), "ts_ms": str(int(time.time() * 1000))}`. Wrap in try/except so a
  feedback-write failure never blocks the reject path (fail-safe). (3) Call `_write_feedback` at
  **all four** reject points immediately before/after the existing
  `self._metrics.increment("rejects_total")`: pre-trade (lines 186-194, reason
  `"pre_trade_block"`), daily-loss (lines 216-227, reason `"daily_loss"`), position-size (lines
  231-233, reason `"position_size"`), exposure (lines 244-246, reason `"exposure"`). Pass
  `confidence=signal.confidence` (in scope at all four points). Add `import time` at top.
- `src/agents/hl_ta_agent.py` — (1) import `hl_risk_feedback` (extend line 19
  `from redis_layer.keys import hl_features`) and
  `from strategy.feedback import compute_feedback_threshold`. (2) Add `import time` at top.
  (3) Add `_read_feedback_threshold(self, symbol: str) -> float`: read
  `self.redis_ops.hash_get(hl_risk_feedback(symbol))`; base =
  `self.config.risk.min_confidence_threshold`; if the hash is empty → return base; parse `ts_ms`,
  if `(int(time.time()*1000) - ts_ms) <= 60_000` apply one delta via
  `compute_feedback_threshold(base, delta=self.config.risk.risk_feedback_threshold_delta,
  cap=self.config.risk.risk_feedback_threshold_cap)` else return base. **NOTE the attribute is
  `self.config` (stored by `BaseAgent.__init__` at `src/agents/base.py:28`), NOT `self._config` —
  there is no `_config` attribute anywhere in the codebase. Wrap the parse in try/except so a malformed
  `ts_ms` falls back to base (fail-safe). (4) In `run_cycle` (lines
  121-139), inside the per-symbol loop **before** `_evaluate_strategies`, compute
  `threshold = self._read_feedback_threshold(symbol)` and pass it into `_evaluate_strategies`. (5)
  In `_evaluate_strategies` (lines 141-179) add a `threshold: float` param; after a strategy returns
  a non-None signal, `if signal.confidence < threshold: continue` (drop — do not publish, do not
  increment `signals_total`). Keep this gate as a single clearly-commented `# Story 213` block, away
  from any 212 prioritization code.

## Files to create
- `src/strategy/feedback.py` — pure helper module (stdlib only). Contains:
  `FEEDBACK_TTL_SEC = 300`, `FEEDBACK_WINDOW_SEC = 60`, and
  `compute_feedback_threshold(base: float, delta: float, cap: float) -> float` returning
  `min(base + delta, base + cap)` (single nudge, hard-bounded). No Redis, no I/O.
- `tests/unit/test_hl_risk_feedback.py` — Risk-side feedback-write tests (see Test plan).
- `tests/unit/test_hl_ta_feedback.py` — TA-side threshold-read + gate tests (see Test plan).
- `tests/unit/test_hl_strategy_feedback.py` — pure-function bounds tests for
  `compute_feedback_threshold` (clamp at base+cap; single delta). **Filename keeps the `test_hl_`
  prefix** so `make test-hl` (which runs `pytest -k "test_hl"`) collects it; a plain
  `test_strategy_feedback.py` would be silently skipped by the HL target.

## New interfaces
*(All new public symbols below must be appended to `memory/interfaces.md` on /finish.)*

```python
# src/redis_layer/keys.py  — NEW helper + NEW KEY_REGISTRY entry
def hl_risk_feedback(symbol: str) -> str:
    """Hash: one-way A2A feedback Risk → TA. {reason, confidence, ts_ms}; TTL 300s."""
    return f"hl:risk:feedback:{symbol}"

# KEY_REGISTRY addition:
#   "hl:risk:feedback:{symbol}": "hash"

# src/strategy/feedback.py  — NEW pure module
FEEDBACK_TTL_SEC: int = 300       # feedback hash TTL (matches AC)
FEEDBACK_WINDOW_SEC: int = 60     # "recent rejection" window (matches AC)
def compute_feedback_threshold(base: float, delta: float, cap: float) -> float:
    """Raised confidence threshold = min(base + delta, base + cap). Single bounded nudge."""

# src/config/schema.py  — RiskConfig new fields
#   risk_feedback_threshold_delta: float = 0.02
#   risk_feedback_threshold_cap:   float = 0.10
```

**Redis key contract (NEW — one-way A2A channel, documented in interfaces.md update):**
`hl:risk:feedback:{symbol}` — Redis **hash**, TTL 300s. Writer: `HLRiskAgent` (on every reject).
Reader: `HLTAAgent` (at cycle start). Fields: `reason` (str, one of
`pre_trade_block|daily_loss|position_size|exposure`), `confidence` (str-float, pre-rejection signal
confidence), `ts_ms` (str-int, wall-clock ms at write). One-way only — TA never writes it, Risk
never reads it.

## Implementation order
1. **Pure helper + registry first (independently testable):** add `compute_feedback_threshold` +
   constants in `src/strategy/feedback.py`; add `hl_risk_feedback` helper + `KEY_REGISTRY` entry in
   `keys.py`. Write `tests/unit/test_hl_strategy_feedback.py`. Run `make test-hl`.
2. **Config:** add the two `RiskConfig` fields + `defaults.yaml` lines. (Loader needs no change —
   `RiskConfig` is plain-dataclass populated from the `risk:` YAML block; verify
   `load_config().risk.risk_feedback_threshold_delta == 0.02` in a test.)
3. **Risk write side:** add `_write_feedback` + wire it into all four reject points in
   `hl_risk_agent.py`. Write `tests/unit/test_hl_risk_feedback.py`.
4. **TA read+gate side:** add `_read_feedback_threshold` + thread `threshold` through
   `_evaluate_strategies` in `hl_ta_agent.py`. Write `tests/unit/test_hl_ta_feedback.py`.
5. Full `make test-hl`, then `make lint`.

## Test plan
Use **`make test-hl`** (HL subset; Makefile sets `PYTHONPATH=src`). Never raw pytest. Reuse the
existing fakeredis + `_redis()`/`_hl_config()`/`_risk_config()`/`_strategy_config()`/`_features()`
helper patterns already present in `tests/unit/test_hl_risk_agent.py` (lines 43-114) and the
`_redis_client_and_ops()`/`_sample_features()` helpers in `tests/unit/test_hl_ta_agent.py` (lines
31-80). The `global_config` fixture (`load_config()`) exists in both files.

- **unit (`tests/unit/test_hl_strategy_feedback.py`)** — `compute_feedback_threshold(0.58, 0.02, 0.10)`
  == `0.60`; with a delta larger than cap (e.g. `delta=0.50, cap=0.10`) result == `0.68` (clamped to
  `base+cap`); never below `base`.
- **unit (`tests/unit/test_hl_risk_feedback.py`)** — drive `HLRiskAgent.run_cycle()` (same setup as
  `test_pre_trade_blocking_rejects` @ test_hl_risk_agent.py:193, which already forces a reject via
  `_strategy_config(pre_trade_min_fields=9, pre_trade_blocking=True)`). Assert
  `ops.hash_get(hl_risk_feedback("BTC"))` has `reason == "pre_trade_block"`, `confidence == "0.65"`,
  and an int-parseable `ts_ms`. Assert the key has a TTL (`ops._r.ttl(hl_risk_feedback("BTC"))` in
  `(0, 300]`). Add one case per reason: daily-loss (mirror `test_daily_loss_cap_rejects` @ line 220,
  expect `reason == "daily_loss"`), position-size (mirror `test_position_size_gate` @ line 246, patch
  `compute_size` → expect `reason == "position_size"`), exposure (mirror `test_exposure_gate` @ line
  272, expect `reason == "exposure"`). Approval path (mirror
  `test_signal_consumption_writes_risk_approved` @ line 139) → assert the feedback key is **absent**
  (`ops.hash_get(...) == {}`).
- **unit (`tests/unit/test_hl_ta_feedback.py`)** — (a) no feedback key → `_read_feedback_threshold`
  returns `global_config.risk.min_confidence_threshold` (0.58). (b) Seed
  `ops.hash_set(hl_risk_feedback("BTC"), {"reason":"daily_loss","confidence":"0.6","ts_ms":str(int(time.time()*1000))})`
  → threshold == `0.60`. (c) Seed with `ts_ms` 120s in the past → threshold falls back to base
  (0.58). (d) **Gate behavior:** stub a strategy via `MagicMock().on_bar` returning a
  `Signal(confidence=0.59)` (pattern from `test_ta_agent_publishes_signal_to_stream` @ line 155);
  with a fresh `daily_loss` feedback hash present (threshold 0.60) → assert
  `ops.stream_len(hl_signals("BTC")) == 0` (dropped). Re-run with no feedback (threshold 0.58) →
  asserts the same 0.59 signal **is** published (`stream_len == 1`). This is the unit-level proxy for
  the ">20% rejection-rate drop" success metric (the >20% figure itself is a paper-trading
  observation, not a unit assertion — note this in the brief output).
- **track boundary** — the existing AST tests (`test_hl_ta_agent.py:405`,
  `test_hl_risk_agent.py:521`) must still pass: do not import `contracts` in either agent.
- **integration/e2e** — none required; this is intra-HL agent wiring with fakeredis-level coverage.

## Documentation updates
- `memory/interfaces.md` — on /finish, append a `## redis_layer/keys.py additions [HL-AGT-03/2026-06-02]`
  stanza for `hl_risk_feedback(symbol) -> str`; a `## strategy/feedback.py [HL-AGT-03/2026-06-02]`
  entry for `compute_feedback_threshold` + the two constants; extend the `config/schema.py` RiskConfig
  line with the two new fields; and add the **one-way A2A feedback channel** contract note under the
  Hyperliquid Redis key list (writer=HLRiskAgent, reader=HLTAAgent, never reverse).
- DOC-004 implementation-log entry on /finish (Story 213 / AGT-03).
- Update the Redis Key Schema section of `CLAUDE.md` (Hyperliquid block) with
  `hl:risk:feedback:{symbol}` — one-way Risk→TA rejection-feedback hash (TTL 300s).
- DOC-009 — only if a genuinely new lesson surfaces (e.g. `hash_set` + `set_ttl` two-step). Likely skip.
- DOC-010 — only if a snag is opened/closed. Likely N/A.

## Do not touch
- Story 212's publication-time prioritization logic in `hl_ta_agent.py` — keep 213's gate physically
  separate (see Sequencing section). 213 lands **after** 212.
- `src/agents/hl_executor_agent.py`, `src/agents/hl_data_pipeline.py` — out of scope.
- No new `RedisOperations` method — `hash_set` + `set_ttl` already cover the TTL write.
- No SDK imports outside `src/venues/*/`, `src/redis_layer/`, or `src/llm/adapters/`.
- No mixing of HL and Polymarket types outside `src/domain/`; no `from contracts import ...` in any
  HL file.
- Do **not** edit `.claude/briefs/current.md` (sibling briefs write in parallel).

## Pre-conditions / notes (verified against source 2026-06-02)
- **Reject points confirmed** in `src/agents/hl_risk_agent.py::_process_signal`: pre-trade
  186-194, daily-loss 216-227, position-size 231-233, exposure 244-246. `symbol` and
  `signal.confidence` are in scope at all four (signal built @ 162-169).
- **TA has no confidence gate today** — `_evaluate_strategies` (hl_ta_agent.py:141-179) publishes
  every non-None strategy signal unconditionally; the 213 gate is genuinely new behavior, not a
  tweak. Strategy confidences are fixed: trend 0.65 (`src/strategy/trend.py:36`), mean_reversion
  0.60 (`src/strategy/mean_reversion.py:42`), breakout 0.62 (`src/strategy/breakout.py:45`).
- **Threshold base** = `config.risk.min_confidence_threshold` (`src/config/schema.py:13` = 0.58;
  `config/defaults.yaml:10` = 0.58). `BaseAgent.__init__` stores the config as **`self.config`**
  (`src/agents/base.py:28`) — the public attribute. **There is NO `self._config`** anywhere in the
  codebase (verified by grep). Inside `HLTAAgent.__init__` the constructor uses the local `config`
  parameter (`sys_cfg = config.system` @ hl_ta_agent.py:63), but in any method *after* construction
  (like `_read_feedback_threshold`) you MUST use `self.config.risk....`. Writing `self._config` will
  raise `AttributeError`. No new plumbing is needed — `self.config.risk` is already populated.
- **TTL write is two-step:** `RedisOperations.hash_set(key, mapping)` has no ttl param
  (`operations.py:25`); call `set_ttl(key, 300)` after (`operations.py:227`). fakeredis honors TTL,
  so `ops._r.ttl(key)` is assertable.
- **`ts_ms` clock:** use `int(time.time() * 1000)` (wall-clock ms) on **both** sides. Rationale:
  `is_data_fresh` and heartbeats already use wall-clock; introducing `domain.clock.SystemClock` here
  would add an unneeded dependency and couple feedback freshness to exchange-clock skew. The 60s
  window and 300s TTL are both wall-clock.
- **Reject metric is `rejects_total`** on the `hl:monitoring:metrics` hash via
  `MetricsEmitter.increment` (`src/monitoring/metrics.py:22` → `hash_increment(hl_monitoring_metrics(), ...)`).
  213 does not change that counter — feedback write is additive alongside it.
- **Schema audit (step 5.5) result:** the only new Redis key is `hl:risk:feedback:{symbol}`, created
  by this brief (helper + `KEY_REGISTRY` entry in `keys.py`). All other referenced keys exist in
  `src/redis_layer/keys.py`: `hl_features` (160), `hl_signals` (185), `hl_risk_approved` (190),
  `hl_monitoring_metrics` (210), `system_data_stale` (65). No hallucinated key/column — audit passes.
- **No `current.md` write** (per orchestrator instruction — parallel sibling briefs).
