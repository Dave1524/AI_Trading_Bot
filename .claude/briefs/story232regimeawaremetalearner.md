# Brief: Regime-aware MetaLearner — per-regime weight profiles (Story 232 / AGT-09)
**Spec:** Notion Sprint 3 / Story 232 (AGT-09)  **Track:** Polymarket  **Date:** 2026-06-03

## Acceptance criteria
Verbatim from the story:
- `learner:weights:current:{regime}` keys exist for each regime
- Weight delta cap (`learning_max_weight_delta = 0.05`) enforced **per regime independently**
- Cold start: all regimes start at `weights:default`
- Unit tests verify **regime switching does not bleed weight updates across regimes**

## SOLID mapping
| Principle | How satisfied | Key file |
|---|---|---|
| S — SRP | Per-regime read/write routing is isolated in small helpers (`_weights_key_for_regime`, `_get_weights_for_regime`, `_seed_regime_weights`); the bounded-update math stays in `weight_updater.py` untouched | `src/agents/learner_agent.py` |
| O — OCP | Adding a regime = a new key value, no code change; `compute_weight_update` already takes `regime` and has `REGIME_BASELINES` | `src/learner/weight_updater.py` (unchanged) |
| L — LSP | `learner:weights:current` stays a valid `LearnerWeights` hash (now mirrors the active regime) — existing readers (Executor, strategist, dashboard) unaffected | `src/contracts/learner_weights.py` |
| I — ISP | Consumers keep reading the single `learner:weights:current`; only the learner agent knows about per-regime keys | `src/agents/executor_agent.py` (unchanged) |
| D — DIP | Agent depends on `redis_ops` + `LearnerWeights` contract + pure `compute_weight_update`; no new I/O coupling | `src/agents/learner_agent.py` |

## Architecture layer map
| File | Layer | Depends on |
|---|---|---|
| `src/redis_layer/keys.py` | shared interface | nothing |
| `src/agents/learner_agent.py` | agent | `BaseAgent`, `LearnerWeights`, `compute_weight_update`, `redis_layer.keys` |
| `src/learner/weight_updater.py` | logic (pure) | unchanged — already regime-aware |

## Files to modify
- `src/redis_layer/keys.py` — add:
  - `learner_weights_current_regime(regime) -> "learner:weights:current:{regime}"` (hash)
  - `learner_weights_default() -> "learner:weights:default"` (hash — cold-start seed)
  - register both in `KEY_REGISTRY`.
- `src/agents/learner_agent.py` — make weight read/write **regime-scoped**:
  - `_initialize()`: also seed `learner:weights:default` (from `ta_default/narrative_default/learner_default`) when absent, and seed each known regime key from default when absent. Keep seeding `learner:weights:current` (back-compat) as today.
  - Add `_weights_key_for_regime(regime: str | None) -> str` → per-regime key, or the legacy `learner:weights:current` when `regime is None`.
  - Replace `_get_current_weights()` usage in `run_cycle` with `_get_weights_for_regime(regime)` (reads the active regime's key; falls back to default seed).
  - In `run_cycle`, after `result = compute_weight_update(current, logs, config, last_n, regime=regime)`: write the result to **`learner:weights:current:{regime}`** (when regime known) **and mirror** to `learner:weights:current` so existing consumers transparently use the active regime's profile. When `regime is None`, behave exactly as today (write only `learner:weights:current`).
  - `_revert_weights`: revert the active regime's key (and mirror to `learner:weights:current`).
  - Per-setup weights (`learner:weights:per_setup:*`) and history (`learner:weights:history`) stay **global** — out of scope for per-regime split (note in code comment).

## Files to create
- `tests/unit/test_learner_regime_weights.py` — per-regime seeding, independence (no bleed), delta-cap-per-regime, cold-start-from-default, mirror-to-current, `regime=None` back-compat.

## New interfaces
```python
# src/redis_layer/keys.py
def learner_weights_current_regime(regime: str) -> str:
    """Hash (LearnerWeights shape) for one regime's active weights.
    regime ∈ Polymarket regime labels from system:regime:current.regime:
    trending_up | trending_down | ranging | volatile | unknown."""
    return f"learner:weights:current:{regime}"

def learner_weights_default() -> str:
    """Hash (LearnerWeights shape): cold-start seed copied into each regime key."""
    return "learner:weights:default"
```
No new dataclass — reuse `LearnerWeights(ta, narrative, learner)` (`to_redis_hash` / `from_redis_hash`).

## Implementation order
1. **keys.py** — add the two helpers + registry entries.
2. **Seeding** (`_initialize`) — write `test_learner_regime_weights.py::test_cold_start_seeds_default_and_all_regimes` first. Seed `learner:weights:default` = `LearnerWeights(ta_default, narrative_default, learner_default)`; seed each regime in the canonical label set from default when its key is empty.
3. **Regime-scoped read** — `_get_weights_for_regime(regime)`; falls back to `learner:weights:default`, then to cold-start `LearnerWeights`.
4. **Regime-scoped write + mirror** — in `run_cycle`, persist update under `learner:weights:current:{regime}` and mirror to `learner:weights:current`. Independence test: drive ≥50 resolved synthetic winning trades while `system:regime:current.regime = "trending_up"`; assert `learner:weights:current:trending_up` moved by ≤ `0.05` and `learner:weights:current:ranging` is still the default (no bleed).
5. **Revert path** — scope to active regime, keep mirror.

## Test plan
- `make test` (Polymarket brief; runs unit + integration).
- `test_learner_regime_weights.py` (use `redis_ops` fakeredis fixture + `default_config`):
  - cold start seeds `learner:weights:default` + every regime key.
  - per-regime delta cap: one update moves the active regime's `learner` weight by exactly ±`learning_max_weight_delta`, clamped [0,1].
  - **no bleed**: updating under regime A leaves regime B's key untouched.
  - mirror: `learner:weights:current` equals the active regime's key after a cycle.
  - `regime=None` (no `system:regime:current`) → legacy single-key behaviour unchanged.
- Re-run `test_learner_weights.py` / `test_learner_weight_history.py` to prove no regression (mirror keeps them green).
- `make lint` clean.

## Documentation updates
- `memory/interfaces.md` — append `learner:weights:current:{regime}` + `learner:weights:default` key contracts (ISO date).
- CLAUDE.md Redis schema (Polymarket section) — add the two keys.
- DOC-004 implementation-log entry on `/finish`.

## Do not touch
- Do **not** change `src/learner/weight_updater.py` math (it is already regime-aware via `REGIME_BASELINES` and the `regime` param) — this story is a **storage** change only.
- Do **not** change `executor_agent.py` / `strategist/context_builder.py` / dashboard reads — the mirror to `learner:weights:current` preserves their contract. (Story text says "Risk Agent reads weights for the current regime"; the actual fusion reader is the **Executor** — the mirror satisfies "current regime, not aggregate" without touching the consumer. ⚠️ confirm at checkpoint.)
- No HL imports/keys — this is Polymarket; regime source is the existing Polymarket `system:regime:current`, **not** Story 231's HL `regime:current:{symbol}`.

## Pre-conditions / notes (decisions to confirm at checkpoint)
- **The learner is already regime-aware** (`learner_agent.py:89` `_get_current_regime()` reads `system:regime:current`; line 179 passes `regime=` into `compute_weight_update`). This story only splits **storage** into per-regime profiles. So in code terms it depends on the *existing Polymarket regime*, not on Story 231 — the Notion "depends on 231" is conceptual.
- **Regime taxonomy**: keys use the **existing 5 Polymarket labels** (`trending_up/trending_down/ranging/volatile/unknown`) that `system:regime:current.regime` and `REGIME_BASELINES` already use — NOT the HL 3-state `TRENDING/RANGE/VOLATILE`. ⚠️ Decision: keep 5-label (low-risk, matches existing baselines/`get_performance_by_regime`) vs. collapse to 3-state. Default = 5-label.
- `weights:default` in the acceptance is implemented as Redis key `learner:weights:default` seeded from `config.learning.{ta,narrative,learner}_default` (1.0 / 0.0 / 0.0).
- Redis keys referenced: `learner:weights:current` (exists), `learner:weights:history` (exists), `system:regime:current` (exists), `learner:health`/`learner:baseline` (exist); **new**: `learner:weights:current:{regime}`, `learner:weights:default`. Schema audit: PASS.
