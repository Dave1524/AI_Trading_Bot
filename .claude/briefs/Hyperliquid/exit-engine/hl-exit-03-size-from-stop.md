# Brief: risk_per_trade_pct config + size from real stop distance (+ fractional Kelly cap)

**Spec:** SPEC-009 S4, S4.1, S4.2  **Track:** HL  **Date:** 2026-06-08  **Story:** 03  **Depends on:** Story 02 (StopPlan)

---

## Goal

Formalize `risk_per_trade_pct` as a first-class config key in `RiskConfig` (schema + YAML + env override), orthogonal to `max_position_pct` which is a NOTIONAL cap. Rework `hl_sizing.compute_size` to size from the REAL `stop_distance` produced by Story 02's `StopPlan` instead of the current `k_atr * atr` proxy — closing the keystone "stop defines the trade and the size" principle (S4, epic principle #1). Add an optional fractional-Kelly cap (1/4 to 1/2 Kelly) as a secondary ceiling that never raises risk above the fixed cap (S4.1, epic principle #9, hl_exit_engine_feedback.md §6).

**Reviewer concerns addressed:** hl_exit_engine_feedback.md §6 (risk_per_trade_pct orthogonal to max_position_pct); EXIT_ENGINE_REVIEW.md §8 (defer vol-targeting — S4.2 DEFERRED, extension point left).

---

## Acceptance criteria

1. `RiskConfig` in `src/config/schema.py` has `risk_per_trade_pct: float = 0.005` (default 0.5%) as a NEW field distinct from `max_position_pct`.
2. `config/defaults.yaml` `risk:` block has `risk_per_trade_pct: 0.005` with an inline comment explaining it is orthogonal to `max_position_pct` (which caps NOTIONAL exposure, not risk).
3. `POLYSCALPER_RISK_PER_TRADE_PCT` env var is wired in `src/config/loader.py` `_ENV_OVERRIDES`.
4. `_validate_config` asserts `0 < risk_per_trade_pct <= 0.05` (no more than 5% risk per trade).
5. New `compute_size_from_stop(signal, capital_usd, stop_distance, config) -> float` in `src/risk/hl_sizing.py`:
   - Formula: `raw = (risk_per_trade_pct * capital_usd) / (stop_distance * signal.price)` — sizes from real stop distance (S4).
   - `notional_cap = capital_usd * max_position_pct`; final = `min(raw, notional_cap)`.
   - When `kelly_enabled=True` and `kelly_win_rate` / `kelly_avg_win_r` / `kelly_avg_loss_r` are provided: compute HL-native Kelly, scale by `kelly_fraction` (0.25–0.5), cap-only (never raises above `raw`).
   - Returns `0.0` if `stop_distance <= 0`, `signal.price <= 0`, `capital_usd <= 0`, or any error.
6. Legacy `compute_size(signal, capital_usd, atr, config) -> float` is KEPT unchanged (backward compatibility) and marked deprecated in its docstring; new callers MUST use `compute_size_from_stop`.
7. `HLTAAgent` (or wherever `compute_size` is currently called) is updated to pass `stop_plan.stop_distance` from Story 02's `StopPlan` into `compute_size_from_stop`; falls back to `compute_size` (ATR proxy) only when `stop_plan` is absent or `stop_distance <= 0`, logging a `WARNING`.
8. `compute_size_from_stop` returns `0.0` during ATR warmup (when `stop_distance` is `None` or `0.0` from Story 02).
9. Sizing formula and Kelly computation are fully self-contained in `src/risk/hl_sizing.py` — no import from `src/contracts/` or `src/risk/position_sizing.py` (Polymarket track boundary).
10. All paths have 100% unit-test coverage: nominal, warmup, cap-active (notional), Kelly cap applied, Kelly cap NOT raised above fixed, missing/invalid inputs → `0.0`.

---

## Files to modify

- `src/config/schema.py` — Add `risk_per_trade_pct: float = 0.005` to `RiskConfig`; add inline comment documenting orthogonality to `max_position_pct`.
- `config/defaults.yaml` — Add `risk_per_trade_pct: 0.005` under `risk:` with explanatory comment.
- `src/config/loader.py` — Add `"RISK_PER_TRADE_PCT": ("risk", "risk_per_trade_pct", float)` to `_ENV_OVERRIDES`; add validation `0 < risk_per_trade_pct <= 0.05` to `_validate_config`.
- `src/risk/hl_sizing.py` — Add `compute_size_from_stop`; deprecate `compute_size` docstring; keep its behaviour intact.
- `src/agents/hl_ta_agent.py` (or wherever sizing is called) — Wire `compute_size_from_stop` with `stop_plan.stop_distance` when available; fallback to `compute_size` with `WARNING` log.

---

## Files to create

- `tests/unit/test_hl_sizing_from_stop.py` — Full unit-test suite for `compute_size_from_stop` (see Test plan section).

---

## New interfaces

```python
# src/risk/hl_sizing.py

def compute_size_from_stop(
    signal: Signal,          # Protocol: must have .price: float
    capital_usd: float,
    stop_distance: float,    # absolute distance in price units (from StopPlan.stop_distance); > 0 required
    config: dict,            # see Config keys below
) -> float:
    """Size from REAL stop distance (SPEC-009 S4, epic principle #1).

    Formula: raw = (risk_per_trade_pct * capital_usd) / (stop_distance * signal.price)
    Notional cap: capital_usd * max_position_pct
    Kelly cap (optional): min(raw, kelly_size) where kelly_size uses HL-native Kelly * kelly_fraction

    Returns 0.0 on warmup (stop_distance <= 0) or any error.

    Config keys (all optional, with defaults):
        risk_per_trade_pct   (default 0.005)  — fraction of capital to risk per trade [SPEC-009 S4]
        max_position_pct     (default 0.003)  — NOTIONAL cap as fraction of capital [SPEC-000]
        kelly_enabled        (default False)  — whether fractional Kelly cap is applied [SPEC-009 S4.1]
        kelly_fraction       (default 0.25)   — Kelly multiplier (0.25–0.5) [SPEC-009 S4.1]
        kelly_win_rate       (default None)   — historical win rate (0–1); Kelly disabled if None
        kelly_avg_win_r      (default None)   — average win in R-multiples; Kelly disabled if None
        kelly_avg_loss_r     (default None)   — average loss in R-multiples (positive); Kelly disabled if None
    """
```

No new Redis keys or endpoints. `StopPlan` is a dependency from Story 02; this story consumes `StopPlan.stop_distance: float` (the absolute stop distance in price units).

---

## Design notes (rule-based + cited)

### Formula — size from real stop (S4, epic principle #1)

```
R = risk_per_trade_pct * capital_usd          # dollar risk per trade
stop_dist_usd = stop_distance * signal.price  # stop distance in USD per unit
raw_units = R / stop_dist_usd                 # units to trade
notional_cap = capital_usd * max_position_pct # hard NOTIONAL ceiling (SPEC-000)
size = min(raw_units, notional_cap / signal.price)
```

`stop_distance` comes from `StopPlan.stop_distance` (Story 02): it is the REAL measured stop gap (ATR-derived or structure-derived), NOT the `k_atr * atr` proxy currently in `compute_size`. This closes the keystone gap: the stop DEFINES the size (Turtle first principle).

### Orthogonality: risk_per_trade_pct vs max_position_pct

- `risk_per_trade_pct` (new): fraction of capital we are WILLING TO LOSE on this trade if stopped out. It controls R. Default 0.5% per hl_exit_engine_feedback.md §6 (suggested 0.5–1.0% for crypto perps). [VERIFY: tune via paper-trade MAE analysis — Story 01]
- `max_position_pct` (existing, 0.3% default per SPEC-000): the NOTIONAL position ceiling — how large a position we can hold as a percentage of capital. This is independent of stop distance. A tight stop can produce a LARGER notional size from the same R%; that is correct behavior and is capped here.
- The two caps interact as `min()`. Neither can be circumvented.

### Fractional Kelly (S4.1, epic principle #9)

Kelly criterion for perps (HL-native — no Polymarket imports):

```
kelly_f = (b * p - q) / b
where:
  b = kelly_avg_win_r / kelly_avg_loss_r   # reward:risk ratio in R-multiples
  p = kelly_win_rate
  q = 1 - p
fractional_kelly_units = (kelly_f * kelly_fraction * capital_usd) / (signal.price)
```

Applied as a CAP ONLY: `size = min(size, fractional_kelly_units)`. Never raises size above the fixed-fractional result. Disabled when `kelly_win_rate`, `kelly_avg_win_r`, or `kelly_avg_loss_r` are absent/None (insufficient history). This matches epic principle #9: Kelly is a ceiling, not the primary sizing engine.

**[VERIFY]:** Kelly params are populated from Story 07 (portfolio heat) or Meta-Learner outputs. In v1 they default to None (disabled). The config dict carries them at runtime; they are NOT schema fields (too dynamic — update from learner state).

### Volatility-targeted allocation — EXPLICITLY DEFERRED (S4.2)

EXIT_ENGINE_REVIEW.md §8 recommends volatility-targeted allocation (`size ∝ target_vol / asset_vol`) as a v2 enhancement. **This story does NOT implement it.** Extension point: `compute_size_from_stop` can accept a future `vol_target_enabled` config key; a v2 wrapper `compute_size_vol_targeted` can sit above `compute_size_from_stop` and pre-scale `capital_usd`. The interface is stable.

### Failure-safe behavior (S9)

- Any `stop_distance <= 0` (warmup from Story 02) → return `0.0`. No trade. Log `DEBUG`.
- Any exception inside the function → return `0.0`. Log `WARNING` with `exc_info=True`.
- `signal.price <= 0` or `capital_usd <= 0` → return `0.0`.
- If Kelly inputs are inconsistent (e.g., `kelly_avg_loss_r <= 0`) → skip Kelly cap silently, use fixed-fractional only.

### Legacy `compute_size` deprecation

The existing `compute_size(signal, capital_usd, atr, config)` uses `k_atr * atr` as a proxy for stop distance. It is correct in shape but uses an ESTIMATED stop rather than the REAL one from StopPlan. It is kept intact (backward compat, Polymarket-independent) and deprecated with a `# DEPRECATED: use compute_size_from_stop` comment. New HL paths must use `compute_size_from_stop`. Old callers that do not yet have a StopPlan fall back to `compute_size` with a `WARNING`.

### Config key reconciliation summary

| Key | Location | Semantics |
|-----|----------|-----------|
| `risk_per_trade_pct` | `RiskConfig` (NEW) | Fraction of capital to risk per trade (R); drives sizing |
| `max_position_pct` | `RiskConfig` (existing) | NOTIONAL ceiling — max position as % of capital |
| `max_position_pct_hard_cap` | `RiskConfig` (existing) | Absolute hard cap above max_position_pct |
| `risk_pct` | sizing `config` dict only | Legacy alias used inside `compute_size` only; NOT in schema |

---

## Test plan

**tests/unit/test_hl_sizing_from_stop.py**

All tests use a minimal `SimpleSignal` stub with `price: float`. No Redis, no mocks beyond the signal.

Cases:

1. **Nominal — fixed-fractional below notional cap**: `capital=10000, risk_per_trade=0.005, stop_dist=0.02, price=100` → raw=25 units; notional_cap=10000*0.003/100=0.3 units? Verify arithmetic: raw=`(0.005*10000)/(0.02*100)`=25 units; notional_cap=`10000*0.003`=30 USD → 30/100=0.3 units; size=min(25,0.3)=0.3. Confirm notional cap binds here.
2. **Nominal — tight stop, notional cap does not bind**: `capital=100000, risk_pct=0.005, stop_dist=0.5, price=50000` → raw=`(500)/(0.5*50000)`=0.02 units; cap=`100000*0.003/50000`=0.006 units; min=0.006. Confirm behavior; adjust params in test so raw < cap to verify the uncapped path too.
3. **Warmup — stop_distance=0.0**: → returns `0.0`.
4. **Warmup — stop_distance=None** (handle if caller passes None): → returns `0.0`.
5. **price <= 0**: → returns `0.0`.
6. **capital <= 0**: → returns `0.0`.
7. **Kelly cap applied (lower than fixed)**: Provide `kelly_enabled=True, kelly_fraction=0.25, kelly_win_rate=0.55, kelly_avg_win_r=1.5, kelly_avg_loss_r=1.0` → compute expected kelly units; verify result = min(fixed, kelly_units).
8. **Kelly cap NOT applied (Kelly is higher than fixed)**: Kelly cap is a ceiling; when kelly_units > fixed, result = fixed.
9. **Kelly inputs missing (None)**: `kelly_enabled=True, kelly_win_rate=None` → Kelly silently skipped; result = fixed-fractional.
10. **Kelly avg_loss_r <= 0**: → Kelly skipped; result = fixed-fractional.
11. **Exception safety**: pass a signal with a property that raises → `0.0` returned, no exception propagates.
12. **Config defaults**: call with empty `config={}` → uses defaults `risk_per_trade_pct=0.005, max_position_pct=0.003`, no crash.
13. **Validate RiskConfig schema**: assert `RiskConfig()` has `risk_per_trade_pct == 0.005`.
14. **Validate loader env override**: set env `POLYSCALPER_RISK_PER_TRADE_PCT=0.01`, call `load_config()` → `config.risk.risk_per_trade_pct == 0.01`.
15. **Validate loader rejects out-of-range**: `POLYSCALPER_RISK_PER_TRADE_PCT=0.10` → `load_config()` raises `ValueError`.

---

## Do not touch

- `src/contracts/` — HL track boundary; no imports.
- `src/risk/position_sizing.py` — Polymarket Kelly; reference ONLY for formula, no import.
- `src/agents/` Polymarket agents (narrative, ta_agent, risk_agent, executor_agent for Polymarket).
- `src/execution/oms.py`, `src/execution/paper_sim.py` — these are downstream of sizing; no changes here.
- `src/pre_trade/context.py` and `src/pre_trade/framework_gate.py` — Story 05/06 territory; no changes here.
- `src/venues/hyperliquid/exchange_client.py` — trigger/tpsl is Story 06 scope.
- Existing `compute_size` behavior — must stay bit-for-bit identical.

---

## Pre-conditions / notes

- **Depends on Story 02**: `StopPlan` dataclass with `stop_distance: float` must exist before `compute_size_from_stop` callers can pass a real value. This story defines the function signature and tests. The wiring in `HLTAAgent` (or wherever sizing is called) requires Story 02 to be merged first; the fallback path in the agent (use `compute_size` when `stop_plan` is absent) covers the window between stories.
- **Stop-engine config is not loader-reachable — fix fits this story (verified 2026-06-08, Story 02 landed).** This story is the config-formalization story (it adds `risk_per_trade_pct` to `RiskConfig` schema + `_ENV_OVERRIDES` + `_validate_config`). Your `risk_per_trade_pct` works because `risk:` is a `_SECTION_CLASSES` schema section. Story 02's stop config under `hyperliquid.exits.stop_engine` is **not** — `load_config()` has no `hyperliquid` entry in `_SECTION_CLASSES`, so the block is dropped, and `load_hl_config()` only parses connection fields. Note (this story does NOT call `compute_stop_plan`, so it is not blocked): while you are already in `schema.py`/`loader.py`/`defaults.yaml`, the cheapest place to close this is to formalize `hyperliquid.exits.stop_engine` into the schema the same way — add an HL exits config section + a `_SECTION_CLASSES` entry — so the Story 06 caller has a real accessor. If left for Story 06, that story must read the sub-dict directly from YAML.
- **[VERIFY] Default risk_per_trade_pct**: 0.5% chosen per hl_exit_engine_feedback.md §6 ("suggest 0.5–1.0% for crypto perps"). Validate against MAE data from Story 01 before going live. Config is tunable without code changes.
- **[VERIFY] Kelly parameter source**: in v1, Kelly is disabled (defaults None). Story 07 (portfolio heat) or Meta-Learner will populate win_rate and R-multiple stats at runtime. The `config` dict passed to `compute_size_from_stop` will carry these live values. Do not hardcode them.
- **[VERIFY] HL maintenance margin**: the relationship between `risk_per_trade_pct`, `max_position_pct`, and liquidation distance is a Story 06 concern (liquidation guard). This story does not add a liquidation check; the NOTIONAL cap (`max_position_pct`) provides a coarse safety margin until Story 06 adds the explicit perps guard.
- **Snag #36**: `PreTradeContextValidator` runs `blocking=False`; `stop_loss=0.0` still passes. This story does not change that gate. Story 05/06 lifts `blocking=True` once real stops are computed. The validator's `_is_filled_stop_loss` check (`stop_loss > 0.0`) will naturally become meaningful once Story 02 + 03 are wired.
- **SPEC-000 0.3% notional reconciliation**: `max_position_pct=0.003` (SPEC-000 default) is a conservative notional ceiling for a small account. With `risk_per_trade_pct=0.005` and a 0.5% stop, `raw = (0.005 * equity) / (0.005 * price)` = `equity / price` (1 full unit!) — the notional cap will almost always bind in practice, which is correct for small accounts. At larger equity or wider stops, `raw < notional_cap` and the risk% governs.
