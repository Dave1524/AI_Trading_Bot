# Brief: Regime-aware MetaLearner — per-regime weight profiles (Story 232 / AGT-09)
**Spec:** Notion Sprint 3 / Story 232  **Track:** Polymarket  **Date:** 2026-06-05

> Storage-routing change ONLY. The pure weight math in `src/learner/weight_updater.py` is already regime-aware (`REGIME_BASELINES` dict at lines 12-18 + `regime` param threaded through `compute_weight_update` at line 37/74 — verified) and is **not touched**. Production changes land in exactly two files (`src/redis_layer/keys.py`, `src/agents/learner_agent.py`); one new test file. The mirror-to-`learner:weights:current` write means **zero consumer edits** anywhere in the system.

## Acceptance criteria
Verbatim from the story:
- `src/redis_layer/keys.py` gains `learner_weights_current_regime(regime)` and `learner_weights_default()` helpers (next to `learner_weights_current` at ~line 45) plus two `KEY_REGISTRY` entries. Additive only.
- Cold start: `learner_agent._initialize()` seeds `learner:weights:default` and each of the 5 regime keys from the default profile.
- `run_cycle()` reads via a new `_get_weights_for_regime(regime)` (replacing `_get_current_weights`) and writes the `compute_weight_update` result to `learner:weights:current:{regime}` AND mirrors the same result to `learner:weights:current` (the aggregate key all existing consumers read).
- Per-regime independence (no bleed): updating regime A leaves regime B at its prior value; verified by a test driving 50+ synthetic resolved trades. The existing +/-0.05 delta cap (`learning_max_weight_delta`) applies per regime via the unchanged `weight_updater` math.
- `_revert_weights` scopes to the active regime and mirrors to the aggregate key. `regime=None` remains back-compatible (falls back to default/aggregate behavior).
- Out of scope (guard with a code comment): per-setup weights (`learner:weights:per_setup:*`) and history (`learner:weights:history`) stay GLOBAL, not per-regime. `weight_updater.py` math must NOT change.

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Per-regime read/write routing is isolated in two small helpers (`_get_weights_for_regime`, `_weights_key_for_regime`) + one seed block in `_initialize`; the bounded-update math stays in `weight_updater.py` untouched | `src/agents/learner_agent.py` |
| O — OCP | Adding a regime = one new label in the seed set + a new key value; no math change. `compute_weight_update` already accepts `regime` and carries `REGIME_BASELINES` | `src/learner/weight_updater.py` (unchanged) |
| L — LSP | `learner:weights:current` stays a valid `LearnerWeights` hash (now mirrors the active regime) — substitutable for every existing reader (Executor, strategist, dashboard) | `src/contracts/learner_weights.py` (unchanged) |
| I — ISP | Consumers keep reading the single `learner:weights:current`; only the learner agent knows about per-regime + default keys | `src/agents/executor_agent.py` (unchanged) |
| D — DIP | Agent depends on `redis_ops` + `LearnerWeights` contract + pure `compute_weight_update`; no new I/O coupling, no new contract | `src/agents/learner_agent.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/redis_layer/keys.py` | shared interface | nothing |
| `src/agents/learner_agent.py` | agent | `BaseAgent`, `LearnerWeights`, `compute_weight_update`, `redis_layer.keys`, `redis_ops` |
| `src/learner/weight_updater.py` | logic (pure) | unchanged — already regime-aware via `REGIME_BASELINES` + `regime` param |
| `tests/unit/test_learner_regime_weights.py` | test | `MetaLearnerAgent`, `RedisOperations`, `load_config`, `fakeredis` |

## Files to modify
- **`src/redis_layer/keys.py`** — additive only, place next to `learner_weights_current` (~line 45):
  - `learner_weights_current_regime(regime: str) -> str` → `f"learner:weights:current:{regime}"` (hash, `LearnerWeights` shape).
  - `learner_weights_default() -> str` → `"learner:weights:default"` (hash — cold-start seed copied into each regime key).
  - Register **both** patterns in `KEY_REGISTRY` (~lines 277-279, next to the existing `learner:weights:*` entries): `"learner:weights:current:{regime}": "hash"` and `"learner:weights:default": "hash"`.
- **`src/agents/learner_agent.py`** — make weight read/write **regime-scoped**:
  - Import the two new helpers from `redis_layer.keys` (extend the existing import block at lines 21-28).
  - Define the canonical Polymarket regime label set as a module constant, e.g. `REGIME_LABELS = ("trending_up", "trending_down", "ranging", "volatile", "unknown")` — must match `REGIME_BASELINES` keys in `weight_updater.py:12-18` and the values `system:regime:current.regime` emits. **Do NOT** use the HL 3-state set (Story 231) — see risk flags.
  - **`_initialize()`** (~lines 70-84): after the existing cold-start seed of `learner_weights_current()`, build the default profile `LearnerWeights(ta=self._learning.ta_default, narrative=self._learning.narrative_default, learner=self._learning.learner_default)`. Seed `learner_weights_default()` from it when its key is empty, and seed each `learner_weights_current_regime(r)` for `r in REGIME_LABELS` from the default profile when its key is empty. Keep seeding `learner_weights_current()` (back-compat) exactly as today. Guard the whole block in the existing try/except so a Redis hiccup never blocks heartbeat start.
  - **Add `_weights_key_for_regime(regime: str | None) -> str`** → returns `learner_weights_current_regime(regime)` when `regime` is a known label, else `learner_weights_current()` (legacy aggregate) when `regime is None`. Treat an unknown/empty regime string the same as `None` (fall back to aggregate) so a malformed `system:regime:current` payload never creates a junk key.
  - **Add `_get_weights_for_regime(regime: str | None) -> LearnerWeights`** (replaces `_get_current_weights` at ~lines 228-236): read the per-regime key; if empty, fall back to `learner_weights_default()`; if that is empty too, return the cold-start `LearnerWeights(ta_default, narrative_default, learner_default)`. Delete `_get_current_weights` (its only caller is `run_cycle`).
  - **`run_cycle()`** (~lines 147-181):
    - Replace `current = self._get_current_weights()` with `current = self._get_weights_for_regime(regime)`. NOTE: `regime` is currently read at line 149 *after* `current` at line 147 — **move the `regime = self._get_current_regime()` call above the `current = ...` line** so the regime-scoped read uses it.
    - After `result, new_last = compute_weight_update(current, logs, config, last_n, regime=regime)` (line 179, called **as-is** — do not change its signature), when `result is not None`: write `result.to_redis_hash()` to **`learner_weights_current_regime(regime)`** when `regime` is a known label, **then unconditionally mirror** `result.to_redis_hash()` to `learner_weights_current()`. When `regime is None`/unknown, the per-regime write is skipped and only the aggregate mirror runs (== today's behaviour). Implement via `self.redis_ops.hash_set(self._weights_key_for_regime(regime), result.to_redis_hash())` for the scoped write plus a separate `self.redis_ops.hash_set(learner_weights_current(), result.to_redis_hash())` mirror — the mirror is **load-bearing** (see risk flags); never drop it.
    - **Leave per-setup writes GLOBAL** (lines 183-196 — `learner_weights_per_setup`) and **leave `_append_history` GLOBAL** (line 182 — `learner_weights_history`). Add a one-line code comment at each: `# OUT OF SCOPE (Story 232): per-setup / history stay GLOBAL, not per-regime.`
  - **`_revert_weights(self, current: LearnerWeights, regime: str | None = None)`** (~lines 289-309): add a `regime` param (default `None` for back-compat). Read prior from the **global** `learner_weights_history()` (history stays global — it is the only revert source available), build `reverted`/`cold` as today, then write to **`self._weights_key_for_regime(regime)`** AND mirror to `learner_weights_current()`. Update the single call site in `run_cycle` (line 166) to `self._revert_weights(current, regime=regime)`. When `regime is None`, behaviour is unchanged (writes aggregate only).

## Files to create
- **`tests/unit/test_learner_regime_weights.py`** — covers cold-start seeding, per-regime independence (no bleed across 50+ synthetic resolved trades), per-regime delta cap, mirror-to-aggregate equality, revert scoping, and `regime=None` back-compat. Reuses the `fake_redis_server` fixture (root `tests/conftest.py:27`) and copies the `_make_agent` + `_write_trade_log` helper pattern from `tests/unit/test_learner_weight_history.py:29-37,137-151`.

## New interfaces
```python
# src/redis_layer/keys.py  (additive — next to learner_weights_current at ~line 45)
def learner_weights_current_regime(regime: str) -> str:
    """Hash (LearnerWeights shape) for one regime's active weights.
    regime in the 5 Polymarket labels emitted by system:regime:current.regime:
    trending_up | trending_down | ranging | volatile | unknown.
    NOT the HL 3-state set — this is Polymarket only (Story 232)."""
    return f"learner:weights:current:{regime}"

def learner_weights_default() -> str:
    """Hash (LearnerWeights shape): cold-start seed copied into each regime key."""
    return "learner:weights:default"

# KEY_REGISTRY additions (~lines 277-279):
#   "learner:weights:current:{regime}": "hash",
#   "learner:weights:default": "hash",
```

```python
# src/agents/learner_agent.py
REGIME_LABELS = ("trending_up", "trending_down", "ranging", "volatile", "unknown")

def _weights_key_for_regime(self, regime: str | None) -> str:
    """Per-regime weights key, or the legacy aggregate key when regime is
    None or an unknown label (back-compat / failure-safe)."""
    if regime in REGIME_LABELS:
        return learner_weights_current_regime(regime)
    return learner_weights_current()

def _get_weights_for_regime(self, regime: str | None) -> LearnerWeights:
    """Read the active regime's weights; fall back to default seed, then cold start.
    Replaces _get_current_weights."""
    data = self.redis_ops.hash_get(self._weights_key_for_regime(regime))
    if data:
        return LearnerWeights.from_redis_hash(data)
    default_data = self.redis_ops.hash_get(learner_weights_default())
    if default_data:
        return LearnerWeights.from_redis_hash(default_data)
    return LearnerWeights(
        ta=self._learning.ta_default,
        narrative=self._learning.narrative_default,
        learner=self._learning.learner_default,
    )

# _revert_weights gains a regime kwarg; scoped write + aggregate mirror:
def _revert_weights(self, current: LearnerWeights, regime: str | None = None) -> None: ...
```
No new dataclass — reuse `LearnerWeights(ta, narrative, learner)` (`to_redis_hash` / `from_redis_hash`, `src/contracts/learner_weights.py`). `compute_weight_update(current, logs, config, last_n, regime=regime)` is called **as-is** — no contract or signature change.

## Test plan
Run with `make test` / `make test-unit` (sets `PYTHONPATH=src`) — never raw pytest. New file `tests/unit/test_learner_regime_weights.py`; reuse `fake_redis_server` fixture + `_make_agent(fake_redis_server)` / `_write_trade_log(redis_ops, trade_id, outcome, filled, ts)` helpers cloned from `test_learner_weight_history.py`. To force a weight update, write >= `learning_update_interval` (50) resolved WIN trades and set `system:regime:current` to `{"regime": "<label>", ...}` via `redis_ops.string_set(system_regime_current(), json.dumps({"regime": "trending_up"}))`.

- **`test_cold_start_seeds_default_and_all_regimes`** (AC-2): construct agent on empty fakeredis, call `agent._initialize()`; assert `hash_get(learner_weights_default())` equals the default profile and `hash_get(learner_weights_current_regime(r))` equals it for every `r in REGIME_LABELS`; assert `learner_weights_current()` still seeded (back-compat).
- **`test_run_cycle_writes_regime_key_and_mirrors_aggregate`** (AC-3): seed regime `trending_up`, write 60 resolved WIN trades, set `system:regime:current.regime = "trending_up"`, run `agent.run_cycle()`; assert `learner_weights_current_regime("trending_up")` advanced (learner weight moved by `learning_max_weight_delta`, clamped [0,1]) AND `learner_weights_current()` (aggregate) equals the regime key field-for-field.
- **`test_per_regime_independence_no_bleed`** (AC-4): seed all regimes at default; drive 60 resolved WIN trades while `regime = "trending_up"`, run a cycle; assert `learner_weights_current_regime("trending_up")` moved by <= `0.05` AND every other regime key (e.g. `ranging`, `volatile`) is **byte-identical to the default profile** (untouched). This is the core "50+ synthetic resolved trades, no bleed" test.
- **`test_per_regime_delta_cap`** (AC-4): one qualifying update under one regime moves `learner` by exactly `+learning_max_weight_delta` (read from `default_config.learning`, never hardcode 0.05); a losing-trade batch moves it by `-learning_max_weight_delta`; both clamp to [0,1].
- **`test_revert_scopes_to_active_regime_and_mirrors`** (AC-5): with history populated, call `agent._revert_weights(current, regime="ranging")`; assert `learner_weights_current_regime("ranging")` got the reverted value AND `learner_weights_current()` mirrors it; assert other regime keys untouched.
- **`test_regime_none_back_compat`** (AC-5): with no `system:regime:current` key set (so `_get_current_regime()` returns `None`), run a qualifying cycle; assert behaviour is legacy single-key — `learner_weights_current()` updated, no per-regime key created, `_revert_weights(current)` (no regime) writes only the aggregate.
- **`test_per_setup_and_history_stay_global`** (AC-6): after a regime-scoped cycle, assert `learner_weights_per_setup(...)` keys (if produced) and `learner_weights_history()` contain **no** `:{regime}` suffix and are written exactly once globally.
- **Regression (no edit, must stay green via the mirror):** `tests/unit/test_learner_weights.py`, `tests/unit/test_learner_weight_history.py`, `tests/unit/test_weight_updater.py`, `tests/unit/test_enhanced_weight_updater.py`, `tests/unit/test_per_setup_weights.py`, `tests/unit/test_learner_circuit_breaker.py`. Plus `make lint` clean.

## Out of scope
- **Per-setup weights** (`learner:weights:per_setup:*`) and **weight history** (`learner:weights:history`) stay **GLOBAL** — not per-regime. Guard each with an inline code comment. History remains the (global) source for `_revert_weights`.
- **No change to `src/learner/weight_updater.py`** — it is already regime-aware (`REGIME_BASELINES` + `regime` param). Storage routing only.
- **No consumer edits.** The mirror to `learner:weights:current` preserves the contract for the Executor (`src/agents/executor_agent.py:488-490`, plain `hash_get`), strategist (`src/strategist/context_builder.py:39`), and dashboard (`src/dashboard_api/routes/learner.py:80`). Do **not** point any of them at per-regime keys.
- **No HL imports or keys.** Regime source is the existing Polymarket `system:regime:current` (read via `system_regime_current()` at `learner_agent.py:92`), **not** Story 231's HL `regime:current:{symbol}`. This story does **not** depend on Story 231.
- No config-schema changes; defaults read from `config.learning.{ta,narrative,learner}_default` (`src/config/schema.py:42-44`) and `learning_max_weight_delta` (line 41).

## Risk flags (carry into implementation)
- **Mirror is load-bearing — never drop it.** Removing the mirror to `learner:weights:current` silently breaks all three confirmed readers above (each reads the aggregate key directly; none knows about per-regime keys). The mirror is exactly what buys zero consumer edits.
- **Lock the regime taxonomy to the 5 Polymarket labels** (`trending_up / trending_down / ranging / volatile / unknown`) that `system:regime:current.regime` and `REGIME_BASELINES` (`weight_updater.py:12-18`) already emit — NOT the HL 3-state set. Bake this into `REGIME_LABELS` and the seed loop.
- **Scope-creep guard:** it is easy to accidentally per-regime-scope `learner_weights_per_setup` or `learner_weights_history` while editing `run_cycle`. Keep them global; flag with comments.
- **Soft-shared touch-point:** `src/redis_layer/keys.py` + `KEY_REGISTRY` is also edited (additively) by Story 233a. Low collision risk; rebase-check if built concurrently.

## Definition of done
- `make test` (or at minimum `make test-unit` during dev, then `make test` before finish) passes; `make lint` clean.
- New `tests/unit/test_learner_regime_weights.py` green and covers every acceptance criterion (cold-start seed, regime write + aggregate mirror, no-bleed independence over 50+ resolved trades, per-regime delta cap, revert scoping + mirror, `regime=None` back-compat, per-setup/history stay global).
- All pre-existing learner/weight tests still pass with no edits (proves the mirror preserved the consumer contract).
- Exactly two production files changed (`src/redis_layer/keys.py` additive, `src/agents/learner_agent.py` routing); `weight_updater.py` and all consumers untouched.
- `/finish`: append the two new key contracts (`learner:weights:current:{regime}`, `learner:weights:default`) to `CLAUDE.md` Redis schema (Polymarket section) + `memory/interfaces.md` (ISO date), and add a DOC-004 implementation-log entry.