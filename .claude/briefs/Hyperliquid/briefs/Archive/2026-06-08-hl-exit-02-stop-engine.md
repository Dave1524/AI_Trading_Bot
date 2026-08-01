# Brief: ATR + Structure Stop Engine (Regime-Adaptive k)
**Spec:** SPEC-009 S3, S3.1  **Track:** HL  **Date:** 2026-06-08  **Story:** 02  **Depends on:** Story 231 (regime_classifier_agent, shipped)

> **⚠ Orchestrator reconciliation (2026-06-08):** The stop→context integration uses the SINGLE builder `build_context_from_signal(..., stop_plan: StopPlan | None = None)` — extend the existing function (the same pattern Story 04 uses to add `target_plan`). Do **not** add a separate `build_context_with_stop`. Anywhere below that says `build_context_with_stop` (returning a tuple), read it as `build_context_from_signal` with the `stop_plan` kwarg; the caller already holds the `StopPlan` it got from `compute_stop_plan(...)`, so no tuple is needed. `src/exits/` is the canonical home for pure exit calculators. See `README.md` in this folder for locked conventions.

## Goal
Implement a pure, rule-based module (`src/exits/stop_engine.py`) that computes a concrete, price-level protective stop BEFORE entry and populates the real `PreTradeContext.stop_loss` field (currently hardcoded `0.0` — Snag #36). The stop is computed from the ATR already in the feature snapshot (`hl:features:{symbol}:latest`) with a regime-adaptive multiplier `k` read from `hl:regime:current:{symbol}` — the first downstream consumer of the publish-only regime key shipped in Story 231. Closes: EXIT_ENGINE_REVIEW.md §3 (regime awareness of stops); hl_exit_engine_feedback.md §2 (volatility-normalized + regime-adaptive ATR-k).

## Acceptance criteria

- `compute_stop_plan(entry_px, side, features, regime_json, config)` returns a `StopPlan` dataclass with `stop_px > 0`, `stop_distance > 0`, `k_used`, `basis` in `{"atr", "structure", "hybrid"}`, and `regime` matching the source regime string (or `"unknown"` when None).
- **LONG**: `stop_px = entry_px - k * atr`; **SHORT**: `stop_px = entry_px + k * atr`. Distance = `abs(entry_px - stop_px)`.
- `k_used` matches the regime mapping (see Design notes) when a valid regime is present.
- Structure override: if `key_level > 0` and `abs(entry_px - key_level) < k * atr`, the stop is placed `buffer_pct` beyond `key_level` instead of a pure ATR stop; `basis="structure"` when structure dominates, `basis="hybrid"` when ATR is wider but structure is noted, `basis="atr"` when no valid structure level.
- VOLATILE regime additionally sets `StopPlan.reduce_size_signal = True` (consumed by Story 03/05 for size reduction); non-VOLATILE sets it `False`.
- Returns `None` when `atr` is `None`/`0` (ATR warmup) or `entry_px <= 0` — caller must treat `None` as "cannot size/trade".
- `build_context_from_signal(..., stop_plan=<StopPlan>)` overwrites `stop_loss` with `stop_plan.stop_px` and sets `exit_rules.invalidation_price = stop_plan.stop_px`. With `stop_plan=None` it returns the Phase-1 placeholder context unchanged (backward-compatible).
- The caller computes `stop_plan = compute_stop_plan(...)` first; when it is `None` (ATR warmup / bad entry) the caller MUST abort the trade (failure-safe) rather than place a naked position.
- Completeness count of the returned `PreTradeContext` increases by at least 2 vs. the Phase-1 baseline (`stop_loss > 0` + `invalidation_price > 0` satisfies `_is_filled_stop_loss` and `_is_filled_exit_rules` in `framework_gate.py`).
- All config values read from `config` dict with documented defaults; no hardcoded constants.
- Zero imports from `contracts/`; no Redis I/O inside `stop_engine.py` (pure function — Redis reads are done by the caller before passing `features` and `regime_json`).
- `make lint` passes; `make test-hl` passes with the new test file.

## Files to modify

- `src/pre_trade/context.py` — extend `build_context_from_signal(symbol, setup_id, side, confidence, exchange_ts, features=None, stop_plan=None)` to accept `stop_plan: StopPlan | None` and, when present, populate real `stop_loss = stop_plan.stop_px` and `exit_rules.invalidation_price = stop_plan.stop_px`. (Story 04 later adds the `target_plan` kwarg the same way.) Import `StopPlan` from `exits.stop_engine` under `TYPE_CHECKING` to avoid a circular import. Adding the kwarg is additive/backward-compatible.
- `config/defaults.yaml` — add `hl.exits.stop_engine` section with keys: `k_atr_trend`, `k_atr_range`, `k_atr_volatile`, `structure_buffer_pct`, `atr_key` (default `"atr_1m"`). See Design notes for defaults.

## Files to create

- `src/exits/__init__.py` — empty package marker (new `exits/` package under `src/`).
- `src/exits/stop_engine.py` — contains the `StopPlan` dataclass and `compute_stop_plan` (pure; no Redis, no `contracts`). The `build_context_from_signal` extension lives in `src/pre_trade/context.py` (Files to modify), not here.
- `tests/unit/test_hl_stop_engine.py` — unit tests (see Test plan).

## New interfaces

```python
# src/exits/stop_engine.py

from __future__ import annotations
from dataclasses import dataclass
from typing import Any

# Pure module: NO runtime import of pre_trade.context (the builder lives there and
# imports StopPlan from here under TYPE_CHECKING — keeps the dependency one-way).

@dataclass
class StopPlan:
    stop_px: float            # absolute price level of the stop
    stop_distance: float      # abs(entry_px - stop_px) in price units
    k_used: float             # ATR multiplier actually applied
    basis: str                # "atr" | "structure" | "hybrid"
    regime: str               # regime string used ("TRENDING"|"RANGE"|"VOLATILE"|"unknown")
    reduce_size_signal: bool  # True when regime == VOLATILE -> Story 03/05 reduces size

def compute_stop_plan(
    entry_px: float,
    side: str,          # "LONG" | "SHORT"  (Side.LONG.value or Side.SHORT.value)
    features: dict[str, Any],
    regime_json: dict[str, Any] | None,  # parsed hl:regime:current:{symbol}; None = no regime yet
    config: dict[str, Any],
) -> StopPlan | None:
    """Compute the protective stop plan.

    Returns None when ATR is unavailable (warmup) or entry_px <= 0.
    Regime-adaptive k (SPEC-009 S3.1):
      TRENDING  -> config["k_atr_trend"]   (default 2.5, Turtle 2N spirit, wider)
      RANGE     -> config["k_atr_range"]   (default 1.5, tighter mean-reversion)
      VOLATILE  -> config["k_atr_volatile"] (default 3.0, wider + reduce_size_signal=True)
      unknown   -> config["k_atr_range"]   (default 1.5, conservative)
    Structure override: if key_level > 0 and abs(entry_px - key_level) < k*atr,
      place stop buffer_pct beyond key_level in the loss direction.
      buffer_pct = config["structure_buffer_pct"] (default 0.001 = 0.1%)
    """
    ...

# --- In src/pre_trade/context.py (Files to modify) — EXTEND the existing builder; do NOT add a new function ---
def build_context_from_signal(
    symbol: str,
    setup_id: str,
    side: str,
    confidence: float,
    exchange_ts: int,
    features: dict[str, Any] | None = None,
    stop_plan: "StopPlan | None" = None,   # NEW (Story 02). Story 04 adds target_plan the same way.
) -> PreTradeContext:
    """When stop_plan is provided, populate the REAL stop:
        ctx.stop_loss = stop_plan.stop_px
        ctx.exit_rules.invalidation_price = stop_plan.stop_px
    When stop_plan is None, behaves exactly as today (Phase-1 placeholders).
    context.py imports StopPlan from exits.stop_engine under TYPE_CHECKING (one-way, no cycle).
    """
    ...
```

No new Redis key helpers needed — callers use existing `hl_features(symbol)` and `regime_current(symbol)` from `redis_layer.keys`.

## Design notes (rule-based + cited)

### ATR source
Read `atr_1m` (or `config["atr_key"]`, default `"atr_1m"`) from the `features` dict — already computed by `StreamingATR` (Wilder smoothing, `src/features/ta.py:14`) and published to `hl:features:{symbol}:latest` by `HLDataPipelineAgent`. Do NOT instantiate `StreamingATR` here. The feature snapshot carries `atr_1m`, `atr_5m`, `atr_15m` (see `src/features/registry.py`). Default to `atr_1m` for the 1m execution timeframe; the config key allows switching to `atr_5m` for wider structure stops without code changes.

### Baseline stop formula (SPEC-009 S3)
```
# Turtle 2N spirit: stop = 2 × ATR(20) from the Turtle rules (Covel, "Complete TurtleTrader", 2007)
# Wilder's ATR is already the standard N / True Range measure used in the original Turtle system.
# k=2.0 is Turtle baseline; regime-adaptive k replaces the fixed constant (S3.1).

stop_distance = k * atr
stop_px_long  = entry_px - stop_distance   # Side.LONG
stop_px_short = entry_px + stop_distance   # Side.SHORT
```

### Regime-adaptive k mapping (SPEC-009 S3.1)
| Regime | k default | Rationale (cited) | reduce_size_signal |
|---|---|---|---|
| TRENDING | 2.5 | Chandelier trend-follow: wider stop lets winners run; Chandelier = HighestHigh - 3×ATR(22) (Le Beau & Lucas, "Computer Analysis of the Futures Market", 1992) — 3× is the absolute ceiling; 2.5× is a practical starting point [VERIFY empirically]. Epic principle #10: stops help trending, tighten only hurts. | False |
| RANGE | 1.5 | Mean-reversion edge: tight stop, quick admit-defeat (hl_exit_engine_feedback.md §2). A 2N stop on a range-bound instrument is usually too wide to be positive-expectancy (SPEC-009 S3.1). [VERIFY via MAE analysis in Story 01] | False |
| VOLATILE | 3.0 | High-volatility: wider stop to survive noise spikes (EXIT_ENGINE_REVIEW.md §3 recommendation: "Reduced size + wider stop"). Signals size reduction (Story 03/05). [VERIFY: 3× may still be inside liq distance — guard in Story 06] | True |
| unknown / None | 1.5 | Conservative fallback when regime key is missing/stale (failure-safe). | False |

[VERIFY] defaults before hardcoding: empirical k calibration requires MAE data from Story 01. The values above are principled starting points; the learner tunes them in v2.

### Structure override (SPEC-009 S3)
`key_level` is populated by `build_context_from_signal` from `oracle_px` (Phase 1 proxy). When a real structure level is present (e.g., from HLTAAgent signal metadata in a future story):
```
# If the structure level is INSIDE the ATR-stop distance from entry,
# the ATR stop may cut through a clean swing point → use structure instead.
if key_level > 0:
    # For LONG: stop wants to be BELOW key_level (support)
    # For SHORT: stop wants to be ABOVE key_level (resistance)
    structure_stop = key_level * (1 - buffer_pct) if side == "LONG" else key_level * (1 + buffer_pct)
    structure_distance = abs(entry_px - structure_stop)
    if structure_distance < stop_distance:
        # Structure is tighter → use structure (closer to entry, faster exit)
        basis = "structure"
    else:
        # ATR is tighter → ATR is already beyond structure; note hybrid
        basis = "hybrid" if key_level > 0 else "atr"
```
When `key_level == 0.0` (Phase 1 oracle_px proxy or missing), `basis="atr"` unconditionally.

### Failure-safe (SPEC-009 S9)
- `compute_stop_plan` returns `None` on any of: `atr is None`, `atr <= 0`, `entry_px <= 0`, unexpected exception (logged; never raises).
- `build_context_with_stop` propagates `None` plan to caller. Caller (HLRiskAgent / HLExecutorAgent in Story 06) MUST abort the trade when `StopPlan is None`.
- This implements the epic tenet #4: "if a protective stop cannot be placed/confirmed, do not hold the position."

### Config surface (SPEC-009 S13)
New keys in `config/defaults.yaml` under `hl.exits.stop_engine`:
```yaml
hl:
  exits:
    stop_engine:
      k_atr_trend: 2.5          # [VERIFY]
      k_atr_range: 1.5          # [VERIFY]
      k_atr_volatile: 3.0       # [VERIFY]
      structure_buffer_pct: 0.001
      atr_key: "atr_1m"
```
These are SPEC-000 overridable via `config/defaults.yaml`. `risk_pct` / `max_position_pct` remain in the sizing config dict (unchanged, orthogonal — SPEC-009 S4).

### Relation to hl_sizing.py (SPEC-009 S4)
`compute_size` in `src/risk/hl_sizing.py:16` currently uses `k_atr * atr` as a PROXY stop distance. After Story 02 ships, Story 03 will replace that proxy with `StopPlan.stop_distance` for true size-from-stop. Story 02 does NOT change `hl_sizing.py` — that coupling is Story 03's scope.

### HL funding [VERIFY]
HL funding is paid hourly (rate quoted as 8h rate / 8, per hl_exit_engine_feedback.md §phase-1-corrections). This affects net target expectancy (Story 04/05) but does NOT change stop placement. No funding calculation in this story.

### HL liquidation distance [VERIFY]
Perps guard (SPEC-009 S6): liq distance must be >= 2-3x stop distance. This guard is Story 06's responsibility (exchange client + position verification). Story 02 provides `StopPlan.stop_distance` as the input; Story 06 checks `liq_px` vs `stop_px`.

## Test plan

### unit: `tests/unit/test_hl_stop_engine.py`
All cases use synthetic dicts — no Redis, no I/O, no live clock.

```
TestComputeStopPlan:
  test_long_atr_stop_basic          — LONG, no structure, TRENDING: stop_px = entry - k_trend*atr
  test_short_atr_stop_basic         — SHORT, no structure, RANGE: stop_px = entry + k_range*atr
  test_volatile_regime_widens_k     — VOLATILE: k_used == k_atr_volatile, reduce_size_signal=True
  test_trending_regime_widens_k     — TRENDING: k_used == k_atr_trend, reduce_size_signal=False
  test_range_regime_tightens_k      — RANGE: k_used == k_atr_range, reduce_size_signal=False
  test_unknown_regime_fallback       — regime_json=None: k_used == k_atr_range (conservative)
  test_atr_warmup_returns_none       — features["atr_1m"]=None -> returns None
  test_atr_zero_returns_none         — features["atr_1m"]=0 -> returns None
  test_entry_px_zero_returns_none    — entry_px=0 -> returns None
  test_entry_px_negative_returns_none — entry_px=-1 -> returns None
  test_structure_override_tighter    — key_level inside ATR stop distance → basis="structure", stop_px beyond key_level
  test_structure_override_wider      — key_level outside ATR stop distance → basis="hybrid" (atr tighter)
  test_no_key_level_is_atr_basis    — key_level=0 → basis="atr" regardless of regime
  test_stop_distance_positive        — stop_distance > 0 in all non-None cases
  test_stop_px_below_entry_for_long  — stop_px < entry_px for all LONG cases
  test_stop_px_above_entry_for_short — stop_px > entry_px for all SHORT cases
  test_custom_k_config_override      — pass custom k_atr_trend=4.0 in config; verify k_used=4.0
  test_custom_atr_key_5m             — config["atr_key"]="atr_5m"; features has atr_5m but not atr_1m → uses atr_5m

TestBuildContextWithStop:
  test_populates_stop_loss           — stop_loss > 0 in returned PreTradeContext
  test_populates_invalidation_price  — exit_rules.invalidation_price == stop_plan.stop_px
  test_returns_none_plan_on_warmup   — atr=None → plan is None, ctx.stop_loss == 0.0
  test_completeness_increases        — completeness_count(ctx) >= completeness_count(baseline_ctx) + 2
  test_no_contracts_import           — ast.parse; assert no "contracts" in imports (track boundary)
```

### integration
Not required for this story. Story 06 covers the live OMS integration path.

## Do not touch
- `contracts/` (HL track boundary — HARD rule)
- Polymarket agents, executor, narrative, learner
- `src/risk/hl_sizing.py` — coupling to `StopPlan.stop_distance` is Story 03
- `src/agents/hl_risk_agent.py` — wiring `build_context_with_stop` into the agent call-site is Story 03/06
- `src/venues/hyperliquid/exchange_client.py` — trigger orders are Story 06
- `src/execution/oms.py` — Story 06 scope

## Pre-conditions / notes

- Story 231 (RegimeClassifierAgent) is **shipped**: `regime_current(symbol)` is live in Redis as a JSON string `{regime, adx, atr_pct, atr_percentile, confidence, symbol, ts_ms}`. This story is the FIRST reader — pass the already-parsed dict (caller does `json.loads(redis_ops.string_get(regime_current(symbol)))`).
- Feature snapshot `hl:features:{symbol}:latest` contains `atr_1m` (and optionally `atr_5m`, `atr_15m`) — confirmed in `src/features/registry.py`. `oracle_px` is also in the snapshot and used as the Phase 1 `key_level` proxy.
- `build_context_from_signal` signature (confirmed from `src/pre_trade/context.py:155`): `(symbol, setup_id, side, confidence, exchange_ts, features)` — `build_context_with_stop` calls it internally and then mutates `stop_loss` and `exit_rules.invalidation_price`.
- `PreTradeContext.stop_loss` field exists and defaults to `DEFAULT_STOP_LOSS = 0.0` (confirmed `src/pre_trade/context.py:17`). `_is_filled_stop_loss` in `framework_gate.py` checks `ctx.stop_loss > 0.0` — a real stop immediately satisfies this gate.
- `ExitPlaybook.invalidation_price` field exists (confirmed `src/pre_trade/context.py:54`). `_is_filled_exit_rules` checks `invalidation_price > 0.0` among others.
- [VERIFY] k defaults before going beyond 500-trade paper validation: run MAE distribution from Story 01 data to calibrate k per regime. The defaults (2.5/1.5/3.0) are starting points derived from cited principles, not empirically validated.
- [VERIFY] HL maintenance margin formula for liq distance guard (Story 06 dependency). Liq check is explicitly OUT OF SCOPE for this story.
- [VERIFY] Turtle N: original spec uses 20-period EMA of True Range (hl_exit_engine_feedback.md §phase-1-corrections); Wilder's ATR uses a different smoothing. `StreamingATR` uses Wilder. The 2× multiplier origin is still valid regardless of smoothing method; note in code comment.
