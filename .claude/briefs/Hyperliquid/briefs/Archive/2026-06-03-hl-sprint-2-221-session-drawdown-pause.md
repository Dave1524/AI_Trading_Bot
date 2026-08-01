# Brief: HL Session P&L target tracking + auto-pause on drawdown (AGT-04, Story 221)
**Spec:** Story 221 (HL Sprint 2, AGT-04)  **Track:** HL  **Date:** 2026-06-03

## Acceptance criteria
_(verbatim from the story)_
- Executor records session start P&L on first trade of the day
- Each cycle compares current P&L against baseline; if drawdown >= threshold, sets `executor:paused = 1` (TTL until midnight UTC)
- Risk reads `executor:paused`; vetoes all new signals while paused
- Open positions still managed (exits not blocked)
- Heartbeat unchanged

**Pinned interpretations (load-bearing — see Pre-conditions for rationale):**
- **Key name divergence:** the story literally writes `executor:paused`, but this is the HL track and both writer (executor) and reader (risk) are HL agents. We standardize on the `hl:`-namespaced key **`hl:executor:paused`** (string; value `"1"` = paused), consistent with every other HL key. A bare `executor:paused` would collide conceptually with the Polymarket `executor:*` namespace and break the KEY_REGISTRY convention.
- **Equity definition:** `equity = realized_pnl + unrealized_pnl`, both in USD. `realized_pnl` = `self._realized_pnl_usd` (executor in-memory accumulator). `unrealized_pnl` = sum over open positions of `(mark - entry_px) * size` for LONG and `(entry_px - mark) * size` for SHORT, where `mark` comes from `hl:features:{symbol}:latest` (`mark_px`, fallback `oracle_px`) per symbol.
- **Drawdown formula (exact):** pause when `(baseline_equity - current_equity) >= session_drawdown_pause_pct * capital_usd`. i.e. an absolute equity drop from the session baseline of at least `session_drawdown_pause_pct` of capital. `session_drawdown_pause_pct` default `0.02` (2%). Comparison uses `>=` (breach at exactly the threshold pauses).
- **Baseline = first fill after 00:00 UTC**, captured as the executor's realized+unrealized equity **at the moment of (and including) that first fill**. Baseline is **persisted in Redis** (`hl:executor:session_baseline`, see New interfaces) keyed by UTC date so a mid-session process restart does not reset it.
- **Exits-not-blocked is satisfied structurally:** every signal that flows through `HLRiskAgent._process_signal` is a NEW entry (TA publishes entry signals to `hl:signals:{symbol}`; risk approves to `hl:risk_approved:{symbol}`; position exits are managed inside `HLExecutorAgent` and never round-trip through risk). Therefore vetoing all paused signals in risk cannot block an exit. This is documented, not enforced with a new code path.

## SOLID mapping
Not exempt (touches two agents + a new Redis contract). The change is deliberately additive — no new abstraction is required because the work is two single-responsibility methods plus a config key.

| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Executor gains exactly two private helpers with one job each: `_session_drawdown_guard()` (compute equity, compare to baseline, set/refresh the pause flag) and `_session_baseline_equity()` (record/load the per-day baseline). Risk gains one read-and-veto branch. No method does more than one thing. | `src/agents/hl_executor_agent.py`, `src/agents/hl_risk_agent.py` |
| O — OCP | Pause threshold is a config-dict value (`session_drawdown_pause_pct`), not a literal. Tightening/loosening or disabling (set high) needs no code edit. The Redis key + helper are added once; future readers extend by reading the key, not by editing the writer. | `src/risk/hl_default_risk_config.py` |
| L — LSP | No new subclass/Protocol. Both agents remain `BaseAgent` subclasses with unchanged `run_cycle()` contract (still returns `None`, still heartbeats). Substitutability of `BaseAgent` preserved. | `src/agents/base.py` (unchanged) |
| I — ISP | No new Protocol introduced (none warranted — see Do not touch). The existing narrow surface (`HLRiskLimits` gate methods, `RedisOperations.string_set/string_get/set_ttl`) is reused as-is; no fat interface added. | `src/redis_layer/operations.py` (reused) |
| D — DIP | Both agents depend on the `RedisOperations` abstraction and the `hl_executor_paused()` key helper, never on a raw `redis` client or a hardcoded key string. The pause flag is the inversion seam: executor writes through the helper, risk reads through the helper — neither imports the other. | `src/redis_layer/keys.py` (helper), `src/redis_layer/operations.py` |

**SOLID red-flag check (step 5.7):** No third-party SDK import added. No `isinstance` / `venue ==` switch. "To change the pause behavior, edit only the config key" — satisfied. No Protocol with 8+ methods (no Protocol added). No file mixes transport + parsing + domain + stream-writing. Gate passes.

## Architecture layer map
Dependency arrows point inward (agents → redis_layer/keys helper + RedisOperations + config dict; no agent→agent import).

| File | Layer | Depends on |
|---|---|---|
| `src/redis_layer/keys.py` | interface (key registry) | nothing (pure string helpers + registry dict) |
| `src/risk/hl_default_risk_config.py` | config (canonical defaults) | nothing |
| `scripts/run_hl.py` (`_DEFAULT_RISK_CONFIG`) | composition root | nothing (inline dict; must mirror the canonical copy) |
| `src/agents/hl_executor_agent.py` | agent | `redis_layer` (keys + ops), `domain.types.Side`, risk-config dict |
| `src/agents/hl_risk_agent.py` | agent | `redis_layer` (keys + ops), risk-config dict, `HLRiskLimits` |
| `tests/unit/test_hl_executor_agent.py` | test | the executor agent + fakeredis |
| `tests/unit/test_hl_risk_agent.py` | test | the risk agent + fakeredis |
| `tests/unit/test_redis_keys.py` | test | `keys.py` registry |

## Files to modify
- `src/redis_layer/keys.py` — add helper `hl_executor_paused() -> str` returning `"hl:executor:paused"` and helper `hl_executor_session_baseline() -> str` returning `"hl:executor:session_baseline"`. Add BOTH to `KEY_REGISTRY`: `"hl:executor:paused": "string"` and `"hl:executor:session_baseline": "string"`. (Registry grows 44 → 46.)
- `src/risk/hl_default_risk_config.py` — add `"session_drawdown_pause_pct": 0.02` to `DEFAULT_HL_RISK_CONFIG`.
- `scripts/run_hl.py` — add the SAME `"session_drawdown_pause_pct": 0.02` key to the inline `_DEFAULT_RISK_CONFIG` (line ~25). **Both copies must stay in sync** (see Pre-conditions: config-dict drift). `_DEFAULT_RISK_CONFIG` is already passed to `HLExecutorAgent(risk_config=...)` at line ~144 and `HLRiskAgent(risk_config=...)` at line ~131, so the new key reaches both running agents with no wiring change.
- `src/agents/hl_executor_agent.py`:
  - Add `import datetime` (or `from datetime import datetime, timezone, timedelta`) at top for UTC-day boundary math.
  - In `__init__`, read `self._session_drawdown_pause_pct = float(risk_config.get("session_drawdown_pause_pct", 0.02))`; add in-memory cache fields `self._session_baseline_equity: float | None = None` and `self._session_date_utc: str | None = None` (UTC date string `YYYY-MM-DD` the baseline belongs to).
  - In `run_cycle()` (~155-169): after the per-symbol `_consume_and_execute` loop and the existing `self._publish_state()`, call `self._session_drawdown_guard()`. Order: consume/execute → `_publish_state()` (so `hl:executor:positions`/`realized_pnl` reflect this cycle's fills) → `_session_drawdown_guard()`. Guard runs every cycle but is a cheap no-op until a baseline exists.
  - Add `_session_equity() -> float`: returns `self._realized_pnl_usd + self._session_unrealized_pnl()`.
  - Add `_session_unrealized_pnl() -> float`: iterate `self._open_positions`; per position read `hl:features:{symbol}:latest`, take `mark_px` (fallback `oracle_px`, else `entry_px` so the term is 0); accumulate `(mark - entry_px) * size` for `Side.LONG`, `(entry_px - mark) * size` for `Side.SHORT`. Wrap feature reads in try/except → treat unreadable symbol as 0 contribution (fail-safe: never crash the guard).
  - Add `_record_session_baseline_if_first_fill()`: invoked from `_apply_fill()` (the only place a fill is realized). Compute `today = datetime.now(timezone.utc).strftime("%Y-%m-%d")`. If `self._session_date_utc != today` OR no baseline yet: this is the first fill of the (UTC) day → set `self._session_baseline_equity = self._session_equity()` **after** the position dict is updated with the new fill (so the baseline includes the just-applied fill), set `self._session_date_utc = today`, and persist via `string_set(hl_executor_session_baseline(), f"{today}|{baseline}")` with TTL to next midnight UTC. On startup/restart, if `self._session_baseline_equity is None`, `_session_drawdown_guard()` first attempts to **load** the persisted baseline (parse `"YYYY-MM-DD|<float>"`); only adopt it if its date == today, else ignore (stale day).
  - Add `_seconds_to_midnight_utc() -> int`: `now = datetime.now(timezone.utc); tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0); return max(1, int((tomorrow - now).total_seconds()))`.
  - Add `_session_drawdown_guard()`: (a) lazy-load persisted baseline if in-memory is None and a same-day persisted value exists; (b) if still no baseline → return (no fills yet today); (c) `dd = self._session_baseline_equity - self._session_equity()`; (d) `if dd >= self._session_drawdown_pause_pct * self._capital_usd:` set/refresh `string_set(hl_executor_paused(), "1", ttl=self._seconds_to_midnight_utc())` and log a WARNING once-ish (log every breach is fine; it self-rate-limits at 1 Hz cycle). Never clears the flag explicitly — it expires at midnight UTC (auto-reset for the new session). Wrap the whole guard in try/except → log + continue (a guard failure must never crash the executor cycle or block exits).
  - **Do NOT reuse the method names `_pause` / `_resume`** — those already exist on `BaseAgent` for the cycle-loop pause/resume callbacks and are wired into `SyncCycleLoop`. Use the names above.
- `src/agents/hl_risk_agent.py`:
  - Import `hl_executor_paused` from `redis_layer.keys` (extend the existing `from redis_layer.keys import (...)` block).
  - In `_process_signal()` (~140): add an **early veto** near the top of the gate sequence — after `symbol = unified.symbol` and after the features read (so `symbol` exists), and BEFORE sizing/pre-trade/daily-loss/position/exposure gates. Read `self.redis_ops.string_get(hl_executor_paused())`; if it == `"1"`: call `self._write_feedback(symbol, "executor_paused", float(unified.confidence))`, `self._metrics.increment("rejects_total")`, log INFO, and `return` (do NOT stream to `hl:risk_approved`). Placing it first short-circuits all downstream work for paused entries. (Reading `string_get` before the `hl:features` read is also acceptable; either order is fine — pick first-thing-in-`_process_signal` for clarity, using `unified.symbol` for the feedback key.)
  - Reject reason string is exactly `"executor_paused"` (matches the existing hardcoded reason style: `pre_trade_block`, `daily_loss`, `position_size`, `exposure`).

## Files to create
- _(none — all edits land in existing modules.)_
- Tests are added to existing files (see Test plan): `tests/unit/test_hl_executor_agent.py`, `tests/unit/test_hl_risk_agent.py`, `tests/unit/test_redis_keys.py`.

## New interfaces
**Redis key contracts (introduced by THIS brief):**

- `hl:executor:paused` — **string**. Value `"1"` = trading paused due to session drawdown. **TTL = seconds until next 00:00 UTC** (auto-clears at the UTC day boundary → automatic session reset; never explicitly deleted by the writer). **WRITER:** `HLExecutorAgent` (sets/refreshes when drawdown breaches). **READER:** `HLRiskAgent` (vetoes new entry signals while present). Helper: `hl_executor_paused() -> str`. Registry: `"hl:executor:paused": "string"`.
- `hl:executor:session_baseline` — **string**. Value format `"YYYY-MM-DD|<equity_float_usd>"`: the UTC date the baseline belongs to plus the realized+unrealized equity at first fill of that day. **TTL = seconds until next 00:00 UTC** (so a restart late in the day re-reads it; a restart after midnight ignores the stale value and re-baselines on the next fill). **WRITER + READER:** `HLExecutorAgent` only (restart-survival of the baseline; risk never reads it). Helper: `hl_executor_session_baseline() -> str`. Registry: `"hl:executor:session_baseline": "string"`.

**Config key (introduced by THIS brief):**
- `session_drawdown_pause_pct: float` (default `0.02`) in the HL risk-config dict — added to `DEFAULT_HL_RISK_CONFIG` (`src/risk/hl_default_risk_config.py`) AND the inline `_DEFAULT_RISK_CONFIG` in `scripts/run_hl.py`. Read by `HLExecutorAgent` as `risk_config.get("session_drawdown_pause_pct", 0.02)`.

**Reject reason string (introduced by THIS brief):**
- `"executor_paused"` — written by `HLRiskAgent._write_feedback(symbol, "executor_paused", confidence)` into `hl:risk:feedback:{symbol}` and counted via `rejects_total`. No new helper; a plain literal matching the existing reject-reason style.

```python
# src/redis_layer/keys.py
def hl_executor_paused() -> str:
    """String: '1' = HL trading paused (session drawdown breach). TTL = seconds to next 00:00 UTC.
    Writer: HLExecutorAgent. Reader: HLRiskAgent (vetoes new entries; never blocks exits)."""
    return "hl:executor:paused"

def hl_executor_session_baseline() -> str:
    """String: 'YYYY-MM-DD|<equity_usd>' — session-start realized+unrealized equity baseline.
    TTL = seconds to next 00:00 UTC. Writer+Reader: HLExecutorAgent only (restart survival)."""
    return "hl:executor:session_baseline"
```

No new Python class, dataclass, Protocol, agent, adapter, or REST/WS endpoint.

## Implementation order
Bottom-up; each step independently testable.

1. **`src/redis_layer/keys.py`** — add the two helpers + two `KEY_REGISTRY` entries. Update `tests/unit/test_redis_keys.py::test_registry_count` to `46` and add type assertions for the two new keys. Run `make test-hl` (or the keys test) → green before touching agents.
2. **Config** — add `session_drawdown_pause_pct: 0.02` to `DEFAULT_HL_RISK_CONFIG` and to the inline `_DEFAULT_RISK_CONFIG` in `scripts/run_hl.py`. (Pure data; covered indirectly by agent tests that pass `_risk_config()`.)
3. **`src/agents/hl_executor_agent.py`** — add baseline + unrealized-PnL + guard helpers, wire baseline capture into `_apply_fill()` and the guard call into `run_cycle()`. Test in `test_hl_executor_agent.py`.
4. **`src/agents/hl_risk_agent.py`** — add the `hl:executor:paused` read + veto branch in `_process_signal()`. Test in `test_hl_risk_agent.py`.
5. Full `make test-hl` green.

## Test plan
**Track = HL. Command: `make test-hl`** (never raw pytest — Makefile sets `PYTHONPATH=src`). All tests use the existing `fakeredis.FakeServer` + `RedisClient`/`RedisOperations` pattern and the module helpers `_hl_config()`, `_risk_config()` (the dict), `_strategy_config()`. Note: HL agent tests live in `tests/unit/test_hl_executor_agent.py` and `tests/unit/test_hl_risk_agent.py` (NOT `test_hl_risk.py`, which is the `HLRiskLimits`/kill-switch/circuit-breaker unit file).

**`tests/unit/test_redis_keys.py`:**
- `test_registry_count` updated `44` → `46`.
- assert `KEY_REGISTRY["hl:executor:paused"] == "string"` and `KEY_REGISTRY["hl:executor:session_baseline"] == "string"`.
- assert `hl_executor_paused() == "hl:executor:paused"`, `hl_executor_session_baseline() == "hl:executor:session_baseline"`.

**`tests/unit/test_hl_executor_agent.py`:**
- **Baseline recorded on first fill of the day:** construct `HLExecutorAgent` with `_risk_config()` (including `session_drawdown_pause_pct`), seed `hl:features:BTC:latest`, push one entry to `hl:risk_approved:BTC`, `_initialize()` + `run_cycle()`; assert a fill occurred (`hl:trade_log:*` written) and `string_get(hl_executor_session_baseline())` is set with today's UTC date prefix and a float equity. Also assert in-memory `agent._session_baseline_equity is not None`.
- **No pause when within threshold:** after the first fill (small/zero unrealized move), `run_cycle()` again; assert `string_get(hl_executor_paused())` is `None` (no flag set).
- **Pause flag set with TTL on breach:** drive equity below `baseline - session_drawdown_pause_pct*capital`. Simplest deterministic path: after baseline is recorded, mutate `agent._open_positions` to an underwater LONG (entry_px high) and set `hl:features:BTC:latest` `mark_px` low so `_session_unrealized_pnl()` is sufficiently negative, then call `run_cycle()` (or `_session_drawdown_guard()` directly). Assert `string_get(hl_executor_paused()) == "1"` AND the key has a positive TTL (`redis_ops.client.ttl("hl:executor:paused") > 0` and `<= 86400`). (Alt deterministic path: directly set `agent._session_baseline_equity` to a known value and `agent._realized_pnl_usd` to baseline − breach, no positions, then call the guard.)
- **Restart re-reads persisted baseline:** with a same-day `hl:executor:session_baseline` already in fakeredis, construct a FRESH agent on the same server, `_initialize()`, ensure `_session_baseline_equity` adopts the persisted value on the first guard call (assert no re-baseline / value matches).
- **Stale-day baseline ignored:** seed `hl:executor:session_baseline` with a YESTERDAY date prefix; fresh agent's guard must NOT adopt it (treated as no baseline → no pause until a new fill re-baselines).
- **Heartbeat unchanged:** assert `system:health:hl_executor` is still published after `run_cycle()` (reuse the existing heartbeat assertion pattern already in this file).

**`tests/unit/test_hl_risk_agent.py`:**
- **Paused → new entry vetoed with `executor_paused`:** seed `hl:executor:paused = "1"`, seed `hl:features:BTC:latest`, publish a TA signal to `hl:signals:BTC`, `_initialize()` + `run_cycle()`. Assert NO entry on `hl:risk_approved:BTC` (`stream_len == 0`), and `hl:risk:feedback:BTC` hash has `reason == "executor_paused"`. Optionally assert `rejects_total` incremented in `hl:monitoring:metrics`.
- **Not paused → normal approval path:** `hl:executor:paused` absent (or `"0"`); same signal flows through and (given sizing/gates pass) appears on `hl:risk_approved:BTC`. This guards against the veto firing when the flag is unset.
- **Paused flag never blocks the exit story (documentation assertion):** add a comment-backed test asserting that `_process_signal` only ever consumes from `hl:signals` (entries) — i.e. confirm there is no exit path through risk. (Lightweight: assert that with paused set, an approved-stream stays empty even across multiple `run_cycle()` calls; exits are executor-internal and out of scope here.)

**Fail-safe assertions (cheap, high value):**
- Guard with unreadable / missing `hl:features` for an open symbol does not raise (treats that symbol's unrealized as 0) — assert `run_cycle()` completes and heartbeat still publishes.

No integration/e2e target — this story is two-agent unit-scoped; the full-pipeline chain is already covered by `test_hl_signal_risk_executor_paper_fill_chain` and is not in scope to extend here.

## Documentation updates
- **`memory/interfaces.md`** — on `/finish`, append the new Redis key contracts with an ISO date stamp: `hl_executor_paused() → str` (`hl:executor:paused`, string, TTL→midnight UTC; writer HLExecutorAgent, reader HLRiskAgent; reject reason `executor_paused`) and `hl_executor_session_baseline() → str` (`hl:executor:session_baseline`, string, TTL→midnight UTC; writer+reader HLExecutorAgent). Note the KEY_REGISTRY count bump 44 → 46 and the `test_redis_keys.py::test_registry_count` update to 46 (mirrors the prior `hl_risk_feedback` precedent in the registry-count history).
- **`Docs/HL-Architecture.md`** — add a one-line note that `HLExecutorAgent` owns the session-drawdown auto-pause (`hl:executor:paused`) and `HLRiskAgent` vetoes new entries while paused; cross-reference the config key `session_drawdown_pause_pct`.
- **DOC-004 implementation log** — entry on `/finish`.
- **DOC-009 lessons learned** — only if genuinely new (e.g. the `_pause`/`_resume` name-clash gotcha, or the two-copy risk-config drift bites again).
- **DOC-010 snag list** — note if the `scripts/run_hl.py` inline-config drift is touched again (candidate to dedupe by importing `DEFAULT_HL_RISK_CONFIG`, but that refactor is OUT of scope here).

## Do not touch
- No SDK imports outside `src/venues/*/`, `src/redis_layer/`, or `src/llm/adapters/`. This brief adds no SDK import at all.
- No mixing of HL and Polymarket types outside `src/domain/`. HL code stays on `src/domain/` event types and `Side.LONG`/`Side.SHORT`; do NOT import from `src/contracts/`.
- Do **not** rename, refactor, or "dedupe" the two HL risk-config copies in this brief (canonical `DEFAULT_HL_RISK_CONFIG` vs inline `_DEFAULT_RISK_CONFIG`) — only ADD the one key to both. The dedupe is a separate, deliberately-deferred cleanup.
- Do **not** introduce a central reject-reasons constants module — `"executor_paused"` stays an inline literal matching the existing style (introduce abstractions on demand, not speculatively).
- Do **not** add HITL approval gates — explicitly OUT of scope (deferred by the sprint).
- Do **not** modify `HLRiskAgent._compute_open_mtm` or the existing daily-loss gate — Story 221's drawdown logic lives in the EXECUTOR; the risk agent only gains the paused-read veto. (`_compute_open_mtm` is the formula reference for the executor's unrealized calc, but the executor keeps its own self-contained method per the locked ownership rule — do not extract a shared helper in this story.)
- Do **not** touch `src/config/schema.py` `RiskConfig` — Story 221's config key lives in the HL risk-config DICT, not the dataclass. (The `RiskConfig` dataclass is Story 223's surface, for `contrarian_signal_delta`.)
- Do **not** change the heartbeat cadence, TTL, or publish path (`HeartbeatPublisher`) — acceptance criterion "Heartbeat unchanged."
- Do **not** reuse `BaseAgent._pause` / `_resume` method names for the session-pause concept (loop-control collision).

## Pre-conditions / notes
**(a) Cross-story implement sequence — 221 → 222 → 223.** Stories 221 and 222 BOTH edit `src/agents/hl_risk_agent.py` and the HL risk-config dict. Implement Story 221 FIRST, then 222 (`position_size_anomaly_*`), then 223 (`contrarian_signal_delta` in the `RiskConfig` dataclass + the TA agent / `hl:executor:positions` read). Each brief is standalone but assumes this order to avoid merge churn in `hl_risk_agent.py` and the risk-config dict.

**(b) Config-dict drift (TWO copies must stay in sync).** The HL risk config exists in two places that are NOT imported from each other: the canonical `DEFAULT_HL_RISK_CONFIG` in `src/risk/hl_default_risk_config.py` AND the inline `_DEFAULT_RISK_CONFIG` in `scripts/run_hl.py` (~line 25). `scripts/run_hl.py` passes the inline copy to BOTH `HLRiskAgent(risk_config=...)` (line ~131) and `HLExecutorAgent(risk_config=...)` (line ~144). **`session_drawdown_pause_pct` MUST be added to BOTH copies** or the running executor never sees the key (it would silently fall back to the `.get(..., 0.02)` default — functional but undocumented/unconfigurable in production). Add to both.

**(c) `hl:executor:paused` namespace divergence from the story text.** The Notion/story acceptance text literally writes `executor:paused`. We standardize on **`hl:executor:paused`** because (1) this is the HL track, (2) both writer and reader are HL agents, (3) every HL key in `KEY_REGISTRY` is `hl:`-namespaced, and (4) a bare `executor:*` key would sit in the Polymarket executor namespace and break the registry convention. This divergence is intentional and recorded here so `/implement` does not "fix" it back to `executor:paused`.

**(d) Pinned load-bearing definitions** (also stated at the top under Acceptance criteria):
- **Equity = realized + unrealized PnL (USD).** Realized from `self._realized_pnl_usd`; unrealized from per-position `(mark − entry_px)*size` (LONG) / `(entry_px − mark)*size` (SHORT) using `hl:features:{symbol}:latest` `mark_px`→`oracle_px`→`entry_px` fallback.
- **Drawdown breach:** `(baseline_equity − current_equity) >= session_drawdown_pause_pct * capital_usd` (use `>=`).
- **Baseline = first fill after 00:00 UTC**, captured INCLUDING that fill, **persisted** to `hl:executor:session_baseline` (`"YYYY-MM-DD|<equity>"`, TTL→midnight UTC) so a mid-session restart does not reset it; a restart after midnight ignores the stale-day value and re-baselines on the next fill.
- **Pause auto-resets at 00:00 UTC** via the key TTL — the executor never explicitly clears `hl:executor:paused`; the new session starts fresh.
- **Exits not blocked = structural:** all risk-gated signals are NEW entries (`hl:signals` → `hl:risk_approved`); exits are executor-internal and never traverse risk, so a blanket veto cannot block an exit. Documented, not separately enforced.

**Schema audit (step 5.5) result — PASS.** Every Redis key referenced by this brief already exists in `src/redis_layer/keys.py` EXCEPT the two this brief introduces (`hl:executor:paused`, `hl:executor:session_baseline`), both listed under New interfaces + Files to modify. Verified present via `rg`: `hl:features:{symbol}:latest` (`hl_features`), `hl:risk_approved:{symbol}` (`hl_risk_approved`), `hl:signals:{symbol}` (`hl_signals`), `hl:risk:feedback:{symbol}` (`hl_risk_feedback`), `hl:executor:positions` (`hl_executor_positions`), `hl:executor:realized_pnl` (`hl_executor_realized_pnl`), `hl:trade_log:{trade_id}` (`hl_trade_log`), `hl:monitoring:metrics` (`hl_monitoring_metrics`), `system:health:{agent}` (`system_health`), `system:data_stale`. No `table.column` SQLite references introduced. No missing/hallucinated keys.

**Line-anchor confirmations (re-read before editing — anchors approximate):**
- `hl_executor_agent.py`: `run_cycle()` 155-169 (loop + `_publish_state()` at 169); `_apply_fill()` 277-310 (realized-PnL accumulation 287-291; position dict write 294-299 — baseline capture goes AFTER this write); `_publish_state()` 353-369; `self._realized_pnl_usd` init line 84; `self._open_positions` init line 83; `self._risk_config` stored line 75.
- `hl_risk_agent.py`: `_process_signal()` 140-269; existing reject reasons `pre_trade_block` (196), `daily_loss` (230), `position_size` (237), `exposure` (251); `_write_feedback` 271-295; `_compute_open_mtm` 297-310 (reference only — do not modify); `from redis_layer.keys import (...)` block 23-29.
- `scripts/run_hl.py`: inline `_DEFAULT_RISK_CONFIG` at 25-37; `HLRiskAgent(...)` at 127 with `risk_config=_DEFAULT_RISK_CONFIG` at 131; `HLExecutorAgent(...)` at 140 with `risk_config=_DEFAULT_RISK_CONFIG` at 144.
- `keys.py`: HL helpers block ~145-221; `KEY_REGISTRY` 225-270 (currently 44 entries; add the two new keys before the closing brace).
- `test_redis_keys.py`: `test_registry_count` at line 87 asserts `== 44` → bump to `46`.

**Environment / patterns:** `RedisOperations.string_set(key, value, ttl=...)` (line 56) supports TTL directly — preferred for setting `hl:executor:paused`/`hl:executor:session_baseline` atomically with their TTL. `set_ttl(key, ttl_sec)` (line 227) is available if a refresh-only path is ever needed. `datetime.now(timezone.utc)` is the UTC clock source (no project clock abstraction needed for a calendar-day boundary; `SystemClock` is for exchange-ts alignment, not wall-clock day math). Fail-safe default per CLAUDE.md: any guard error → log + continue (never crash the cycle, never block exits).
