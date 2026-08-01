# Brief: HL Position-size anomaly rule (reject size > 3x rolling median)
**Spec:** Story 222 (sprint-2; was AGT-05 HITL)  **Track:** HL  **Date:** 2026-06-03

## Acceptance criteria
- HLRiskAgent computes rolling-50 trade median size per symbol
- New signals with proposed size > 3x median get rejected with reason `position_size_anomaly`
- Threshold (3x) and window (50) both config-driven
- Falls back to absolute cap when window not yet full

## SOLID mapping

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | `hl_position_anomaly.py` does ONE thing: pure statistics on a list of sizes (median + boundary test). No Redis, no agent state, no I/O. The agent owns orchestration; the module owns the math. | `src/risk/hl_position_anomaly.py` |
| O — OCP | Threshold and window are read from the HL risk-config dict, not hardcoded — tuning the rule needs zero code change. The pure functions take `multiplier`/`window` as args, so a future caller can reuse them with different policy. | `src/risk/hl_default_risk_config.py`, `src/risk/hl_position_anomaly.py` |
| L — LSP | No new class hierarchy; functions are free functions with stable signatures. The gate returns nothing new — it reuses the existing reject path (`_write_feedback` + early `return`), substitutable with the other four gates. | `src/agents/hl_risk_agent.py` |
| I — ISP | Two narrow free functions (`median_position_size`, `is_size_anomalous`) — no fat interface. Consumers import only what they call. No Protocol needed (no polymorphism). | `src/risk/hl_position_anomaly.py` |
| D — DIP | The gate depends on the pure module (an abstraction over "is this size anomalous"), not on a stats SDK. No third-party import. Recent-size history is an in-process deque the agent owns — no direct DB/SDK coupling in the gate. | `src/agents/hl_risk_agent.py` → `src/risk/hl_position_anomaly.py` |

**Note:** This is a behavioural gate addition, not a config/docs-only brief, so the full SOLID audit applies (no exemption). No SDK imports introduced. No `isinstance`/venue switch introduced. No Protocol with 8+ methods. No WS/parse/convert mixing.

## Architecture layer map

| File | Layer | Depends on |
|---|---|---|
| `src/risk/hl_position_anomaly.py` | pure logic (risk math) | stdlib `statistics` only — nothing project-internal |
| `src/agents/hl_risk_agent.py` | agent (orchestration) | `risk.hl_position_anomaly` (pure), existing `HLRiskLimits`, `_write_feedback` |
| `src/risk/hl_default_risk_config.py` | config (data) | nothing |
| `scripts/run_hl.py` (inline `_DEFAULT_RISK_CONFIG`) | composition root | nothing |
| `tests/unit/test_hl_position_anomaly.py` | test (pure) | `risk.hl_position_anomaly` |
| `tests/unit/test_hl_risk_agent.py` | test (agent) | `agents.hl_risk_agent` + fakeredis |

Dependency arrows point inward: the agent depends on the pure module; the pure module depends on nothing. Config is plain data consumed by the agent. No inward arrow is violated.

## Files to modify
- `src/agents/hl_risk_agent.py` —
  1. Add `from collections import deque` and `from risk.hl_position_anomaly import is_size_anomalous` imports.
  2. In `__init__`, after `self._risk_config = risk_config`, add a per-symbol recent-approved-size store seeded from the window config:
     `self._recent_sizes: dict[str, deque[float]] = {}` and read the window once:
     `self._anomaly_window = int(risk_config.get("position_size_anomaly_window", 50))`,
     `self._anomaly_multiplier = float(risk_config.get("position_size_anomaly_multiplier", 3.0))`.
     (deques are created lazily per symbol with `maxlen=self._anomaly_window`.)
  3. In `_process_signal`, insert the NEW anomaly gate **immediately after the existing `check_position_size` gate** (currently lines ~235–239, after `size_usd` is computed at line ~234) and **before** the exposure gate (line ~249). Logic:
     ```
     sizes = self._recent_sizes.get(symbol)
     if sizes is not None and len(sizes) >= self._anomaly_window and is_size_anomalous(
         size_usd, list(sizes), self._anomaly_multiplier, self._anomaly_window
     ):
         self._write_feedback(symbol, "position_size_anomaly", signal.confidence)
         self._metrics.increment("rejects_total")
         return
     ```
  4. On the APPROVE path (immediately before or after `self.redis_ops.stream_add(hl_risk_approved(symbol), ...)` at line ~266), record the approved `size_usd` into the per-symbol deque:
     ```
     self._recent_sizes.setdefault(symbol, deque(maxlen=self._anomaly_window)).append(size_usd)
     ```
     Record **only on approval** so the median reflects sizes the system actually accepted (consistent with "rolling trade median size", not rejected proposals).
- `src/risk/hl_default_risk_config.py` — add two keys to `DEFAULT_HL_RISK_CONFIG`:
  `"position_size_anomaly_multiplier": 3.0,` and `"position_size_anomaly_window": 50,`.
- `scripts/run_hl.py` — add the SAME two keys to the inline `_DEFAULT_RISK_CONFIG` dict (~line 25). This file is a second, hand-maintained copy that is NOT imported from `hl_default_risk_config.py`; if the keys are not added here too they never reach the running agents. (See Pre-conditions (b).)

## Files to create
- `src/risk/hl_position_anomaly.py` — pure, no-I/O anomaly logic. Two free functions (signatures below). Uses only stdlib `statistics`. Fail-safe: never raises, returns conservative defaults.
- `tests/unit/test_hl_position_anomaly.py` — unit tests for the pure module: median correctness (odd/even/single/empty); the 3x boundary (exactly 3x → NOT anomalous; just over 3x → anomalous); window-not-full → `is_size_anomalous` returns `False` (no-op); zero/negative median guard.

## New interfaces

New pure module `src/risk/hl_position_anomaly.py`:

```python
def median_position_size(sizes: list[float]) -> float:
    """Return the median of `sizes`. Returns 0.0 for an empty list. Never raises."""

def is_size_anomalous(
    proposed: float,
    sizes: list[float],
    multiplier: float,
    window: int,
) -> bool:
    """True iff len(sizes) >= window AND median(sizes) > 0 AND proposed > multiplier * median(sizes).

    Returns False when the window is not yet full (len(sizes) < window) — the
    absolute cap (HLRiskLimits.check_position_size) remains the guard in that regime.
    Returns False when median <= 0 (degenerate / warmup). Never raises.
    """
```

New reject reason string (no new module required — match the existing inline style in `HLRiskAgent`): `"position_size_anomaly"`, written via the existing `_write_feedback(symbol, reason, confidence)` into the existing `hl:risk:feedback:{symbol}` hash. A central reject-reasons constants module is OPTIONAL boy-scout work and is explicitly NOT required by this story (introduce abstractions on demand).

**Redis keys / streams:** NONE created by Story 222. The gate only reads/writes contracts that already exist:
- reads `hl:executor:positions` (string), `hl:executor:realized_pnl` (string), `hl:features:{symbol}:latest` (string) — already consumed earlier in `_process_signal`.
- reject path writes `hl:risk:feedback:{symbol}` (hash) via `_write_feedback` — existing helper.
- approve path writes `hl:risk_approved:{symbol}` (stream) — existing helper.

**hl:executor:paused** (string; Story 221's new key, helper `hl_executor_paused()`, registry entry `hl:executor:paused -> string`) is introduced by **Story 221**, NOT by this brief. Listed here only to record the cross-story dependency; Story 222 does not read, write, or create it.

## Implementation order
Bottom-up, each step independently testable:
1. **Pure module** — write `src/risk/hl_position_anomaly.py` (`median_position_size`, `is_size_anomalous`). Write `tests/unit/test_hl_position_anomaly.py` first (TDD): median cases, 3x boundary (==3x not anomalous, >3x anomalous), window-not-full no-op, median<=0 guard. `make test-hl` → green on the pure module before touching the agent.
2. **Config** — add `position_size_anomaly_multiplier=3.0` / `position_size_anomaly_window=50` to BOTH `src/risk/hl_default_risk_config.py` AND the inline `_DEFAULT_RISK_CONFIG` in `scripts/run_hl.py`.
3. **Agent wiring** — add the deque store + window/multiplier reads in `HLRiskAgent.__init__`; insert the anomaly gate after `check_position_size`; append approved `size_usd` to the per-symbol deque on the approve path.
4. **Agent tests** — extend `tests/unit/test_hl_risk_agent.py`: (a) proposed size > 3x median → rejected with `position_size_anomaly` (seed the deque to a full window of small sizes, patch `compute_size` to force a large proposed size); (b) window not full → this rule does NOT reject (a large proposed size with an under-full deque still reaches approval / the existing gates). `make test-hl` → green.

## Test plan
Track = HL. Command = `make test-hl` (sets PYTHONPATH=src; never raw pytest).

- **unit (pure)** — `tests/unit/test_hl_position_anomaly.py`:
  - `median_position_size`: odd-length, even-length (mean of middle two), single element, empty → 0.0.
  - `is_size_anomalous` boundary: with a full window of sizes whose median is `m`, `proposed == 3*m` → `False`; `proposed` slightly above `3*m` → `True`.
  - window-not-full: `len(sizes) < window` → `False` regardless of `proposed`.
  - degenerate: median `<= 0` (e.g. all zeros) → `False` (no divide-by-zero, no false reject).
- **unit (agent)** — `tests/unit/test_hl_risk_agent.py` (fakeredis FakeServer + RedisClient/RedisOperations; existing `_hl_config()`, `_risk_config()`, `_strategy_config()`, `_features()` helpers):
  - **anomaly reject:** construct agent, `_initialize()`, pre-fill `agent._recent_sizes["BTC"]` with a full window (e.g. 50 entries of `100.0` → median 100). Seed `hl_features("BTC")`, publish a BTC signal, `patch("agents.hl_risk_agent.compute_size", return_value=<size that makes size_usd > 3*median but still under the absolute position_size cap>)`, `run_cycle()`, then assert `ops.hash_get(hl_risk_feedback("BTC")).get("reason") == "position_size_anomaly"` and `ops.stream_len(hl_risk_approved("BTC")) == 0`. (Mirror `test_position_size_writes_feedback` at test_hl_risk_feedback.py ~158, which already patches `compute_size`.)
    - Sizing note: pick the override so `size_usd = compute_size_return * mark_px` exceeds `3 * median` but does NOT exceed `max_position_pct * capital` (else the earlier `check_position_size` gate fires first and you assert the wrong reason). With `mark_px=50_000`, `capital=10_000`, `max_position_pct=0.05` → absolute cap = $500. Median of 50×$100 = $100; `3×median = $300`. A `size_usd` of ~$400 is `> $300` (anomalous) and `< $500` (passes absolute cap). Choose the `compute_size` return accordingly (e.g. return a per-unit size such that `size * mark_px ≈ 400`), OR seed the deque with smaller sizes so the 3× band sits comfortably below $500.
  - **window-not-full no-op:** same setup but pre-fill `agent._recent_sizes["BTC"]` with FEWER than `window` entries (e.g. 5), force a large proposed `size_usd` that is still under the absolute cap; `run_cycle()`; assert the anomaly rule did NOT reject — i.e. `ops.hash_get(hl_risk_feedback("BTC"))` is empty/None for the anomaly reason and the signal reaches `hl_risk_approved` (or is only stopped by a later existing gate, not by `position_size_anomaly`).
  - **regression:** existing approve-path test (`test_signal_consumption_writes_risk_approved`) still passes — a fresh agent (empty deque) must approve normally; the gate is a pure no-op until a symbol's deque fills.
- **integration / e2e** — none required; this is a single-agent in-process gate. Do not add e2e.

## Documentation updates
- `memory/interfaces.md` — on `/finish`, append the new pure module under a `## risk/hl_position_anomaly.py [Story-222/2026-06-03]` heading with both function signatures. **No new Redis key contract is introduced by Story 222**, so there is no Redis-key line to append for this story. (Per the plan-feature interface-registry rule: append any new public interface; here that is the two free functions only. Note the rule explicitly to satisfy the workflow even though no Redis key changes — if the implementer adds an optional reject-reasons constants module, append that too.)
- `Docs/DOC-004-Development_Plan.md` — implementation-log entry on `/finish` (Story 222 landed; anomaly gate + config keys).
- `Docs/DOC-009-Lessons_Learned.md` — only if genuinely new (e.g. the approved-not-filled deque tradeoff proves material). Otherwise skip.
- `Docs/DOC-010-Snag_List.md` — add a snag noting the in-memory deque loses history on process restart and measures **approved** (not **filled**) sizes; flag the durable-SQLite upgrade (wire `DatabaseManager` into `HLRiskAgent` + a per-symbol `get_hl_fills` query) as the future hardening path. Also (optional) note the standing `_DEFAULT_RISK_CONFIG` two-copy drift between `scripts/run_hl.py` and `src/risk/hl_default_risk_config.py` if not already logged.

## Do not touch
- `HLRiskAgent.__init__` signature — do NOT add a `DatabaseManager` / `db` parameter. ~20 test construction sites and `scripts/run_hl.py` pass positional/keyword args without it; changing the signature is out of scope for this story (see data-source rationale in Pre-conditions (d)). The in-memory deque needs no constructor change.
- `src/risk/hl_limits.py` — the existing `check_position_size` absolute-cap gate stays exactly as-is; it IS the fallback when the window is not full. Do not fold the anomaly logic into it (SRP: absolute cap vs. peer-relative anomaly are two concerns).
- `src/risk/hl_sizing.py` — sizing math is unchanged.
- `src/config/schema.py` `RiskConfig` dataclass — Story 222's keys live in the HL **risk-config dict**, NOT the GlobalConfig dataclass. (Only Story 223's `contrarian_signal_delta` goes into the dataclass.)
- `src/agents/hl_executor_agent.py` — untouched by 222. (Story 221 owns the executor; 222 is risk-only.)
- `src/agents/hl_ta_agent.py` — untouched by 222. (Story 223 owns TA.)
- HITL / human-approval gates — explicitly OUT of scope (deferred by the sprint). This story replaces the old AGT-05 HITL approval with an automatic rule; do not reintroduce any human-in-the-loop path.
- No SDK imports outside `src/venues/*/`, `src/redis_layer/`, or `src/llm/adapters/`. No mixing of HL and Polymarket types outside `src/domain/`. HL code imports from `src/domain/`, never `src/contracts/`. Use `Side.LONG` / `Side.SHORT`.

## Pre-conditions / notes
**(a) Cross-story implement sequence — 221 → 222 → 223.** Stories 221 and 222 both edit `src/agents/hl_risk_agent.py` and the HL risk-config dict (both copies). Implement in order to avoid merge churn: **221 (executor session-drawdown pause + the `hl:executor:paused` read in risk) → 222 (this story) → 223 (TA contrarian).** This brief is a standalone doc but assumes 221 has either landed or is being implemented immediately before; the anomaly gate is independent of 221's pause gate and they coexist as separate early-return gates in `_process_signal`.

**(b) Config-dict drift (two copies, must stay in sync).** The canonical HL risk-config defaults live in `DEFAULT_HL_RISK_CONFIG` (`src/risk/hl_default_risk_config.py`), but `scripts/run_hl.py` defines its OWN inline `_DEFAULT_RISK_CONFIG` (~line 25) that is **not imported** from the canonical module. Any new HL-risk-config key MUST be added in BOTH places or it never reaches the running agents. Story 222 adds `position_size_anomaly_multiplier=3.0` and `position_size_anomaly_window=50` to both.

**(c) Story 221 namespace divergence (recorded here for cross-story coherence).** Story 221's new Redis key is standardized as `hl:executor:paused` (HL `hl:`-namespaced, helper `hl_executor_paused()`, registry `hl:executor:paused -> string`), even though the Notion spec literally writes `executor:paused`. Rationale: both agents are HL track and every HL key is `hl:`-namespaced. Story 222 does not touch this key; the note exists only so all three sprint-2 briefs agree on the name. Writer = HLExecutorAgent; reader = HLRiskAgent.

**(d) Data-source decision (the load-bearing definition this story must pin down): in-memory per-symbol deque of recent APPROVED sizes.**
  - **Why not SQLite `hl_fills`:** `HLRiskAgent.__init__` (src/agents/hl_risk_agent.py:44–62) takes NO `DatabaseManager`/`db` handle today. `scripts/run_hl.py` constructs the risk agent (lines 127–134) WITHOUT the `db` it already created at line 107 and passes only to the executor (line 146). Wiring a DB handle into the risk agent is a constructor-signature change rippling through ~20 unit-test call sites + integration tests + the composition root — disproportionate to one gate, and the focus notes explicitly permit the deque fallback. There is also no per-symbol "most recent N" repo helper today (`get_hl_fills(db, since_ts, limit)` returns all-symbol ordered by `ts DESC`), so a clean SQLite path would also need a new query.
  - **Why the deque is the correct population anyway:** `hl_fills` rows are written by the **executor** only AFTER a fill (post-approval, post-execution) and would never include the size just proposed by risk. The acceptance criterion is "rolling-50 **trade** median size per symbol" used to flag an outlier proposal; the directly comparable population is the recent sizes the **risk gate approved**. The deque (`maxlen = window`) gives an O(1) rolling window with zero new I/O.
  - **Two tradeoffs to document (DOC-010 snag):** (1) the deque is process-local and **loses history on restart** — after a restart the window refills from empty, so the anomaly gate is a no-op until `window` approvals accumulate (during which the absolute cap is the only size guard — acceptable, matches the "window not full → fall back to absolute cap" criterion); (2) it measures **approved** sizes, not **filled** sizes (a signal approved here may still be rejected/partially filled downstream by the executor/paper-sim). Durable SQLite-backed medians (DB handle + new per-symbol query) is the documented future upgrade, deliberately deferred.

**(e) "Falls back to absolute cap when window not yet full" mapping.** When `len(self._recent_sizes[symbol]) < window` (including the not-yet-created / empty-deque case), `is_size_anomalous` returns `False` and the gate is skipped entirely. The existing `HLRiskLimits.check_position_size` absolute-cap gate (which runs immediately BEFORE this gate, lines ~235–239) remains the size guard in that regime. No separate absolute-cap call is added inside the anomaly path — the fallback IS the pre-existing gate. State this explicitly in the implementation.

**(f) Gate ordering / control flow (verified against src/agents/hl_risk_agent.py @ 2026-06-03).** `_process_signal` runs gates as sequential early-returns: pre_trade (~196) → daily_loss (~219–232) → **position_size absolute cap (~235–239)** → **[NEW: position_size_anomaly]** → exposure (~249–253) → APPROVE via `stream_add(hl_risk_approved(symbol), …)` (~266). `size_usd` is computed once at line ~234 as `signal.size * ref_for_usd` and is reused by the new gate (no recompute). Every reject uses `self._write_feedback(symbol, reason, confidence)` + `self._metrics.increment("rejects_total")` + `return`; the new gate follows that exact idiom. `_write_feedback` is fail-safe (swallows its own errors) so it can never alter the reject decision.

**(g) Schema audit result (run 2026-06-03 via `rg` against `src/`).** Every Redis key referenced by this brief already exists in `src/redis_layer/keys.py` (helper + `KEY_REGISTRY` entry): `hl:features:{symbol}:latest`, `hl:executor:positions`, `hl:executor:realized_pnl`, `hl:risk:feedback:{symbol}`, `hl:risk_approved:{symbol}`, `hl:signals:{symbol}`. SQLite `hl_fills.size` exists (`src/storage/schema.py:193`) but is NOT used by this story (see (d)). The only NOT-yet-existing key in the cross-story set, `hl:executor:paused`, is introduced by **Story 221** and is listed under this brief's **New interfaces** as a cross-story dependency, not created here. Audit passes: Story 222 introduces no new Redis key/stream/table, only the pure module `src/risk/hl_position_anomaly.py` (its own "Files to create").
