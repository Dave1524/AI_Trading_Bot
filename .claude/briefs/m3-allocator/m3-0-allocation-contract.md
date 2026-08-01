# Brief: M3.0 — Allocation contract (config type, family taxonomy, Redis key, knobs)
**Track:** Hyperliquid  **Date:** 2026-06-15  **Type:** North Star M3 — foundation (the shared seam)
**Epic:** [M3 — Deterministic allocator + portfolio risk](https://app.notion.com/p/37b8d7681ede816fa55ee7db45296de2) · plan: [`README.md`](README.md)
**Depends on:** nothing. **Blocks:** m3-1, m3-2, m3-3, m3-4. **MERGE TO MASTER before the fan-out branches.**

## Why
All four M3 stories share one seam: the shape of the allocation config the allocator publishes and everyone else reads, the `setup_id → family` taxonomy the correlation limits key off, the Redis key, and the config knobs. Define it **once, first**, with no behavior attached, so the four downstream briefs build on a stable contract instead of each inventing one. This is the `AllocationConfig` the Vision (§6) calls "an *allocation config* the deterministic kernel consumes next tick."

## What (the task)
A new pure package `src/allocator/` holding the allocation **types + taxonomy** (no I/O, no Redis, no agent loop — those are m3-1), plus the Redis key helper and config knobs. Three concerns, three small files.

1. **`src/allocator/config.py` — `AllocationConfig`** (frozen dataclass, the published contract):
   - Fields: `allocator_id: str`, `ts_ms: int`, `source: str` (`"deterministic"` | `"floor"`), `regime_by_symbol: dict[str, str]` (snapshot of inputs, for audit), `active: dict[str, bool]` (per `setup_id`), `weights: dict[str, float]` (per `setup_id`, ≥ 0), `families: dict[str, str]` (per `setup_id`).
   - Accessors with **fail-safe-to-floor defaults**: `is_active(setup_id) -> bool` (default **True** when unknown), `weight_for(setup_id) -> float` (default **1.0** when unknown), `family_for(setup_id) -> str` (default `"unknown"`).
   - `to_json() -> str` / `from_json(raw: str | None) -> AllocationConfig` — `from_json(None)` and any parse/validation error returns a **floor config** (`source="floor"`, empty dicts → every accessor returns the floor default). Never raises.
   - A `floor() -> AllocationConfig` classmethod/factory for "no opinion — behave as today."

2. **`src/allocator/families.py` — family taxonomy**:
   - `DEFAULT_FAMILIES: dict[str, str] = {"hl_trend_continuation": "momentum", "hl_breakout": "momentum", "hl_mean_reversion": "reversion"}`.
   - `resolve_families(setup_ids, overrides) -> dict[str, str]` — merges defaults with a config override map; unknown `setup_id` → `"unknown"`.
   - Rationale (comment): trend-continuation and breakout are the **same directional momentum bet** in a trend — the family tag is what lets the portfolio-risk layer (m3-2) stop them concentrating. This is config-declared on purpose to decouple M3 from the unmerged M1 strategy-registry (see README §4.5).

3. **`src/allocator/__init__.py`** — export `AllocationConfig`, `DEFAULT_FAMILIES`, `resolve_families`.

4. **Redis key** — in `src/redis_layer/keys.py`, add a plain function (match the existing style, e.g. `hl_executor_positions()` at the `hl:` block) and register it:
   ```python
   def hl_allocator_config() -> str:
       """JSON string: current portfolio allocation snapshot from the slow-loop allocator.

       Writer: HLAllocatorAgent (off critical path, ~300s). Readers: HLRiskAgent
       (per-cycle, cached + fail-safe to floor) and the dashboard risk-contribution view.
       Shape: AllocationConfig.to_json() — {allocator_id, ts_ms, source, regime_by_symbol,
       active{setup_id:bool}, weights{setup_id:float}, families{setup_id:str}}.
       """
       return "hl:allocator:current_config"
   ```
   Add `"hl:allocator:current_config": "string"` to `KEY_REGISTRY`. **Also add the key + helper to `CLAUDE.md`'s Hyperliquid Redis schema block** (the registry is documented there).

5. **Config knobs — in BOTH dicts** (`src/risk/hl_default_risk_config.py::DEFAULT_HL_RISK_CONFIG` and `scripts/run_hl.py::_DEFAULT_RISK_CONFIG`), one commented block:
   - `allocator_enabled: bool` — **default `False`** (floor-only rollout; see README §7 fork — Dave may set `True`).
   - `allocator_interval_sec: float` — default `300.0`.
   - `allocator_min_weight_floor: float` — default `0.25` (guards capital fragmentation; consumed by m3-1/m3-2).
   - `allocator_max_concurrent_strategies: int` — default `3` (all three; consumed by m3-2).
   - `allocator_max_family_heat_R: float` — default `2.0` (consumed by m3-2).
   - `allocator_family_overrides: dict` — default `{}` (override `DEFAULT_FAMILIES`).
   - `allocator_regime_rules: dict` — the deterministic floor table (consumed by m3-1). Default:
     ```python
     {"TRENDING": ["hl_trend_continuation", "hl_breakout"],
      "RANGE":    ["hl_mean_reversion"],
      "VOLATILE": [],            # no active set in VOLATILE (matches shipped volatile veto)
      "unknown":  ["hl_trend_continuation", "hl_mean_reversion", "hl_breakout"]}
     ```
   Document each knob in `hl_default_risk_config.py` (the canonical, commented copy); `run_hl.py` carries the same values with a one-line `# see hl_default_risk_config.py` pointer, matching the existing blocks there.

## Where (integration points — verified)
- **Key style:** `src/redis_layer/keys.py` — plain functions + `KEY_REGISTRY` dict (no builder). Mirror `hl_executor_positions()`.
- **Config dicts:** `scripts/run_hl.py:27` (`_DEFAULT_RISK_CONFIG`) and `:89` (`_DEFAULT_STRATEGY_CONFIG`); canonical `src/risk/hl_default_risk_config.py`. Allocator knobs go in the **risk** dict (`_DEFAULT_RISK_CONFIG` / `DEFAULT_HL_RISK_CONFIG`).
- **Real `setup_id`s** (verified): `hl_trend_continuation` (`src/strategy/trend.py:15`), `hl_mean_reversion` (`src/strategy/mean_reversion.py:19`), `hl_breakout` (`src/strategy/breakout.py:21`).
- **Regime vocabulary** (verified at the writer): `TRENDING`/`RANGE`/`VOLATILE` from `src/strategy/regime_classifier.py:17-19`, published by `RegimeClassifierAgent._publish` (`src/agents/regime_classifier_agent.py:134`). Treat any other string (incl. `unknown`, missing) as `"unknown"`.

## Design notes (not forks — decided)
- `AllocationConfig` is a **frozen dataclass**, not Pydantic — it's a domain value object, matches `Signal` (`src/strategy/base.py`). JSON (de)serialization is hand-rolled in `to_json`/`from_json`, fail-safe.
- Accessors default to the **floor** (active=True, weight=1.0) so every consumer that forgets a key still behaves as today. This is the single most important property — test it hard.
- `src/allocator/` is venue-neutral substrate: it may import `src/domain/` but **must not** import `src/contracts/` (Polymarket) or any SDK. No Redis, no DB, no agent loop in this package — those arrive in m3-1.

## Tests (TDD) — `tests/unit/test_allocator_config.py`
- `to_json` → `from_json` round-trips an `AllocationConfig` exactly.
- `from_json(None)` and `from_json("garbage")` and `from_json("{}")` → a floor config: `is_active(x)` True, `weight_for(x)` 1.0 for any `setup_id`; never raises.
- `is_active` / `weight_for` / `family_for` return floor defaults for unknown `setup_id`.
- `resolve_families` merges defaults + overrides; unknown → `"unknown"`; momentum set = {trend_continuation, breakout}.
- Key helper returns the exact string; `KEY_REGISTRY` contains it.
- Gate: `make test-hl` + `make lint`.

## Out of scope / don't
- **No allocator agent, no Redis writes, no regime/journal reads** — that's m3-1. This brief is types + taxonomy + key + knobs only.
- **No sizing, no risk gates** — m3-4 / m3-2.
- Don't put I/O or a loop in `src/allocator/` — keep it pure.

## Ops
Pure foundation — nothing to restart. Merge to master so the fan-out branches see it.
