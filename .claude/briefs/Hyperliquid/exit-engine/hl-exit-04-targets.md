# Brief: Take-profit targets — asymmetric + trailing, net-of-costs, expectancy-based

**Spec:** SPEC-009 S5, S5.1, S5.2, S7  **Track:** HL  **Date:** 2026-06-08  **Story:** 04  **Depends on:** Story 02 (StopPlan / R unit)

## Goal

Compute take-profit targets, partials, and trailing rules before entry using a `TargetPlan` dataclass and write the result into `PreTradeContext.exit_rules` (targets/partials/invalidation_price). Targets are regime-selected: TRENDING markets use a Chandelier trail (`HighestHigh - 3*ATR(22)`); RANGE markets use a fixed minimum-R target. Every computed gross target is adjusted for net-of-costs (funding + fees + slippage) so only net-positive-expectancy targets are accepted (SPEC-009 S5.1). The hard "Reward:Risk >= 2:1" rule is removed and replaced with "positive net expectancy after costs" (SPEC-009 S7). The breakeven-after-1R option is a tunable config flag, not a default (SPEC-009 S5.2). A time-based stop is generalized from the Polymarket `time_in_trade` concept to HL perps (SPEC-009 S5). Closes reviewer concerns: EXIT_ENGINE_REVIEW.md §6 (slippage in expectancy), §10 (remove 2:1 as design rule); hl_exit_engine_feedback.md §4 (net expectancy math), §8 (tunable breakeven/partials); epic principles #4 (asymmetric payoff), #6 (manage the winner), #7 (partial scale-outs), #8 (time stops).

## Acceptance criteria

- `TargetPlan` dataclass is defined in `src/exits/target_planner.py` with fields: `regime`, `gross_target_1_px`, `net_target_1_px`, `gross_target_2_px` (optional), `net_target_2_px` (optional), `trailing_atr_multiplier` (float or None), `partial_size_pct` (float), `breakeven_after_1r` (bool), `time_stop_bars` (int or None), `expected_net_r` (float), `cost_deduction_r` (float).
- `compute_target_plan(entry_px, stop_plan, features, regime, config) -> TargetPlan | None` returns `None` when ATR is missing/None; never raises; all inputs validated.
- TRENDING regime: trailing rule activated (`trailing_atr_multiplier = chandelier_k`); fixed target set at `>= min_r_trending * R`; gross Chandelier value computed as `HighestHigh - chandelier_k * ATR(chandelier_period)` where `chandelier_k` defaults to 3.0 and `chandelier_period` defaults to 22. [VERIFY: empirically confirmed for trend-following strategies].
- RANGE regime: fixed target at `min_r_range * R`; trailing rule `None`; no Chandelier.
- VOLATILE regime: `compute_target_plan` returns `None` (do not trade — no valid target in lockout).
- Net target = gross target adjusted for `entry_slippage + stop_slippage + taker_fee_entry + taker_fee_exit + expected_funding_cost`; `net_target_1_px` is always >= `entry_px + min_net_r * R` for LONG (or `entry_px - min_net_r * R` for SHORT) else returns `None`.
- `expected_net_r` is computed as `(net_target_1_px - entry_px) / R` for LONG (sign-corrected for SHORT); must be > 0.0 to pass.
- `cost_deduction_r` = total cost in USD / (R in price units * size); stored for later MAE/MFE analysis (Story 01 dependency).
- `breakeven_after_1r` defaults to `False` and is read from config; when True, executor logic is expected to move stop to entry after price reaches `entry_px + 1*R` (SPEC-009 S5.2). This story only computes and stores the flag; execution is Story 06.
- `partial_size_pct` defaults to 0.0 (no partial). When configured, first target takes `partial_size_pct` of size; remainder runs trail or second target.
- `time_stop_bars` (int) is read from config key `time_stop_bars_<regime>` or `time_stop_bars_default`. `None` when not configured. Executor monitors bar count (Story 06 responsibility); this story populates the field.
- `build_context_from_signal()` in `src/pre_trade/context.py` is updated to accept a `target_plan: TargetPlan | None` arg and populate `exit_rules.targets`, `exit_rules.partials`, `exit_rules.invalidation_price` from it. When `target_plan is None`, `targets = []`, `partials = []` (passthrough existing default — Snag #36 still permits empty but logs warning).
- All tests pass `make test-hl` without raw pytest.

## Files to modify

- `src/pre_trade/context.py` — update `build_context_from_signal(symbol, setup_id, side, confidence, exchange_ts, features=None, stop_plan=None, target_plan=None) -> PreTradeContext`; populate `exit_rules.targets` from `target_plan.net_target_1_px` (and optionally `net_target_2_px`); populate `exit_rules.partials` from `target_plan.partial_size_pct` (as price level or size fraction); populate `exit_rules.invalidation_price` from `stop_plan.stop_px` (Story 02 output, already dependency). No changes to `ExitPlaybook` dataclass shape.
- `src/risk/hl_sizing.py` — add `stop_distance_usd(entry_px, stop_px, size) -> float` helper used by `TargetPlanner` to compute R in USD. No signature changes to `compute_size`.
- `config/defaults.yaml` — add new keys under `hl_risk:` (see Config surface below).

## Files to create

- `src/exits/__init__.py` — empty, marks the `exits` package (HL track; no imports from `contracts/`).
- `src/exits/target_planner.py` — contains `TargetPlan` dataclass and `compute_target_plan(entry_px, stop_plan, features, regime, config) -> TargetPlan | None` function; contains `_net_target(gross_px, entry_px, side, cost_r, r_dist) -> float` helper; contains `_cost_r(size, r_dist, config) -> float` that sums `entry_slippage_bps + exit_slippage_bps + taker_fee_bps + expected_funding_cost_r` from config.
- `src/exits/chandelier.py` — `ChandelierTrail` stateful class: `update(high: float, atr: float) -> float | None`; tracks rolling highest-high over `period` bars (default 22); returns `highest_high - k * atr`; returns `None` during warmup (fewer than `period` bars seen). Stateless helper `chandelier_level(highest_high, atr, k) -> float` for single-bar computation.
- `tests/unit/test_hl_target_planner.py` — unit tests (see Test plan).
- `tests/unit/test_hl_chandelier.py` — unit tests for `ChandelierTrail` (see Test plan).

## New interfaces

```python
# src/exits/target_planner.py

from __future__ import annotations
from dataclasses import dataclass

@dataclass
class TargetPlan:
    regime: str                          # TRENDING | RANGE | VOLATILE
    gross_target_1_px: float             # before cost deduction
    net_target_1_px: float               # after cost deduction (never negative)
    gross_target_2_px: float | None      # second target for partials (optional)
    net_target_2_px: float | None
    trailing_atr_multiplier: float | None  # None = fixed target only; non-None = Chandelier k
    partial_size_pct: float              # 0.0 = no partial; e.g. 0.5 = 50% at T1
    breakeven_after_1r: bool             # tunable flag (SPEC-009 S5.2)
    time_stop_bars: int | None           # None = no time stop; e.g. 30 bars
    expected_net_r: float                # net R at first target (must be > 0)
    cost_deduction_r: float              # total cost in R units (stored for MAE/MFE)


def compute_target_plan(
    entry_px: float,
    stop_plan: "StopPlan",              # from Story 02: stop_px: float, stop_distance: float, r_unit: float
    features: dict,
    regime: str,
    config: dict,
) -> TargetPlan | None:
    """Compute take-profit targets for an HL perps entry.

    Returns None if:
    - regime == VOLATILE
    - ATR is None or missing from features
    - net_expected_r <= 0 after cost deduction
    - entry_px or stop_plan.r_unit <= 0
    Never raises.
    """
    ...


# src/exits/chandelier.py

class ChandelierTrail:
    """Stateful Chandelier exit tracker.

    Tracks highest-high over `period` bars (default 22).
    Returns None during warmup.
    """
    def __init__(self, period: int = 22, k: float = 3.0) -> None: ...
    def update(self, high: float, atr: float) -> float | None: ...
    def reset(self) -> None: ...


def chandelier_level(highest_high: float, atr: float, k: float = 3.0) -> float:
    """Stateless single-bar Chandelier level. LONG: HH - k*ATR; SHORT: LL + k*ATR."""
    ...
```

No new Redis keys in this story. `TargetPlan` is an in-process dataclass passed through `build_context_from_signal` -> `ExitPlaybook`. The serialized form is the existing `exit_rules` JSON in `hl:trade_log:{trade_id}`.

## Design notes (rule-based + cited)

### Regime mapping (SPEC-009 S5, S3.1)

| Regime   | Target style              | Trail?       | Source principle |
|----------|--------------------------|--------------|-----------------|
| TRENDING | Fixed R floor + Chandelier trail | Yes, Chandelier k=3.0, period=22 | Epic #4, #6; hl_exit_engine_feedback §2 |
| RANGE    | Fixed R target only      | None         | Epic #4, #10 (stops hurt in mean-reversion) |
| VOLATILE | No target — abort        | N/A          | Epic design tenet #4 (failure-safe) |

Reads `regime_current(symbol)` key (JSON written by `RegimeClassifierAgent`, Story 231) at plan compute time. If key is missing or stale, defaults to RANGE (conservative: fixed target).

### Chandelier trail formula (SPEC-009 S5; [VERIFY])

```
Chandelier_LONG  = HighestHigh(period=22) - k * ATR(22)
Chandelier_SHORT = LowestLow(period=22)  + k * ATR(22)
```

`k = 3.0` (default config: `chandelier_k`). Period = 22 (default config: `chandelier_period`). [VERIFY: "Chandelier 3*ATR(22)" confirmed in hl_exit_engine_feedback.md §Phase1-Corrections]. ATR source: `features["atr_1m"]` from `hl:features:{symbol}:latest` (already computed by `StreamingATR` in `src/features/ta.py` — do NOT recompute). When `atr_1m` is `None`, `compute_target_plan` returns `None`.

TRENDING first target is set at `max(chandelier_level, entry_px + min_r_trending * R)` to ensure a minimum floor before the trail takes over. This prevents the Chandelier from triggering immediately at flat-ATR.

### Cost deduction formula (SPEC-009 S5.1, S6; EXIT_ENGINE_REVIEW.md §6)

```
cost_r = (entry_slippage_bps + exit_slippage_bps + taker_fee_entry_bps + taker_fee_exit_bps) / 10_000 * entry_px / r_unit
       + expected_funding_r
```

Where `expected_funding_r` estimates funding accrual over the expected hold:

```
expected_funding_r = |funding_rate| * funding_intervals_expected * entry_px * size / r_unit_usd
```

[VERIFY: HL funding is paid hourly, rate from `features["funding_rate"]` which is the 8h rate per domain/events.py Funding model — divide by 8 to get per-hour rate; `funding_intervals_expected` defaults to config `expected_hold_hours` (default 4)]. Funding sign matters: positive funding_rate means LONG pays SHORT; subtract from LONG net target, add to SHORT net target.

```
net_target_1_px = gross_target_1_px - cost_r * r_unit      # LONG
net_target_1_px = gross_target_1_px + cost_r * r_unit      # SHORT
```

If `net_target_1_px` does not satisfy `(net_target_1_px - entry_px) / r_unit >= min_net_r_config`, returns `None`. Default `min_net_r_config = 1.0`. This replaces the hard "2:1" requirement with a cost-aware expectancy gate (SPEC-009 S7; EXIT_ENGINE_REVIEW.md §10; hl_exit_engine_feedback.md §4).

### Net expectancy computation (SPEC-009 S7; EXIT_ENGINE_REVIEW.md §10)

```
expected_net_r = (net_target_1_px - entry_px) / r_unit     # LONG (negative if SHORT)
```

Stored in `TargetPlan.expected_net_r`. The positivity check (`expected_net_r > 0`) replaces the "2:1" filter. Strategy-level expectancy (`E = win_pct * avg_win_r - loss_pct * avg_loss_r`) is a downstream metric tracked by Story 01 MAE/MFE; this story supplies the `net_target_1_px` and `cost_deduction_r` fields for that analysis.

### Breakeven-after-1R (SPEC-009 S5.2)

Config flag `breakeven_after_1r` (bool, default `False`). When `True`, stored in `TargetPlan.breakeven_after_1r` so Story 06 executor can move the stop to `entry_px` once mark price reaches `entry_px + 1 * r_unit` (LONG). [Note per epic principle #6: breakeven-at-1R is CONTESTED — it can cut winners in trend environments; this is why it is a tunable flag, not a default. TRENDING regime should default to `False`; RANGE regime may benefit from `True`.]

### Partial scale-outs (SPEC-009 S5; epic principle #7)

When `partial_size_pct > 0`, executor (Story 06) reduces position by that fraction at `net_target_1_px` and lets the remainder run to `net_target_2_px` or the trailing stop. Reduces variance; may lower expectancy in trends. Default `partial_size_pct = 0.0`. Config `partial_size_pct_trending = 0.0`, `partial_size_pct_range = 0.5` (RANGE gets a partial because targets are fixed; TRENDING runs the full position with the trail).

### Time stop (SPEC-009 S5; epic principle #8)

```
time_stop_bars = config.get(f"time_stop_bars_{regime.lower()}", config.get("time_stop_bars_default", None))
```

Read directly from config as an int; `None` means disabled. Units are 1m bars. Executor (Story 06) is responsible for counting bars and flattening. This story only populates the `TargetPlan.time_stop_bars` field. Generalized from the Polymarket `time_in_trade` concept for HL.

### Failure-safe behavior (SPEC-009 S9; epic design tenet #4)

1. ATR is `None` or missing from features → return `None` → caller (HLRiskAgent or build_context_from_signal) produces empty `exit_rules.targets = []`. PreTradeContextValidator (blocking=False / Snag #36) logs warning. No trade is placed.
2. Computed `expected_net_r <= 0` (costs exceed gross target) → return `None`.
3. Regime is `VOLATILE` → return `None`.
4. Any exception inside `compute_target_plan` is caught, logged, and returns `None`.
5. `net_target_1_px` must be strictly beyond stop_px (i.e., on the winning side); if not → return `None`.

These failure modes all produce `None`, which propagates to empty `exit_rules.targets`, which Story 06 and the PreTradeContextValidator will eventually block at the Phase-2 acceptance gate when `blocking=True` is set (Snag #36, DOC-010 line 70).

### Config surface (SPEC-009 S13)

All added under `hl_risk:` in `config/defaults.yaml`:

```yaml
hl_risk:
  # Target planner — SPEC-009 S5, S5.1, S5.2, S7
  chandelier_k: 3.0               # Chandelier multiplier [VERIFY: confirmed 3.0]
  chandelier_period: 22            # Chandelier lookback period [VERIFY: confirmed 22]
  min_r_trending: 1.5              # Minimum R floor for TRENDING first target
  min_r_range: 2.0                 # Minimum R for RANGE fixed target
  min_net_r: 1.0                   # Minimum net R after costs (replaces 2:1)
  partial_size_pct_trending: 0.0   # No partial in trend (let winners run)
  partial_size_pct_range: 0.5      # 50% partial at T1 in range
  breakeven_after_1r: false        # Tunable (SPEC-009 S5.2); default OFF
  time_stop_bars_trending: null    # No time stop for trends (null = disabled)
  time_stop_bars_range: 60         # 60-bar time stop in range (60 minutes)
  time_stop_bars_default: null     # Fallback for any unclassified regime
  # Cost model for net expectancy (SPEC-009 S5.1, S6)
  entry_slippage_bps: 5.0          # Expected entry slippage
  exit_slippage_bps: 5.0           # Expected exit slippage (stop market or target)
  taker_fee_entry_bps: 2.5         # HL taker fee entry leg
  taker_fee_exit_bps: 2.5          # HL taker fee exit leg
  expected_hold_hours: 4           # For funding accrual estimate [VERIFY: HL hourly funding]
```

`risk_per_trade_pct` (sizing) is orthogonal and lives in Story 03 config extension. These target keys are additive to the existing `hl_risk:` block.

## Test plan

### unit: tests/unit/test_hl_chandelier.py

- `test_warmup_returns_none` — fewer than `period` updates return `None`.
- `test_after_warmup_returns_value` — after `period` updates with constant high/ATR, returns `high - k * atr`.
- `test_tracks_highest_high` — spike in high raises Chandelier level; drop in high does NOT lower it within the window.
- `test_reset_clears_state` — after reset, warmup restarts.
- `test_chandelier_level_stateless` — `chandelier_level(hh=100, atr=2.0, k=3.0)` == 94.0.
- `test_short_direction` — confirms the SHORT formula is symmetric (LL + k*ATR).

### unit: tests/unit/test_hl_target_planner.py

- `test_volatile_regime_returns_none` — `compute_target_plan` with VOLATILE regime returns `None`.
- `test_missing_atr_returns_none` — features without `atr_1m` returns `None`.
- `test_none_atr_returns_none` — features with `atr_1m=None` returns `None`.
- `test_range_fixed_target_long` — RANGE + LONG: `net_target_1_px > entry_px`; `expected_net_r > 0`; `trailing_atr_multiplier is None`; `partial_size_pct == 0.5` (default RANGE partial).
- `test_range_fixed_target_short` — RANGE + SHORT: `net_target_1_px < entry_px`; `expected_net_r > 0`.
- `test_trending_target_has_chandelier` — TRENDING: `trailing_atr_multiplier == config chandelier_k`; `net_target_1_px` is at or above `entry_px + min_r_trending * R`.
- `test_cost_deduction_reduces_net_target` — net target is less favorable than gross by cost deduction.
- `test_high_cost_returns_none` — when slippage+fees+funding exceed gross target, returns `None`.
- `test_expected_net_r_stored` — `plan.expected_net_r > 0` for valid plan; `plan.cost_deduction_r > 0`.
- `test_breakeven_flag_propagates` — config `breakeven_after_1r=True` → `plan.breakeven_after_1r is True`.
- `test_breakeven_flag_default_false` — no config → `plan.breakeven_after_1r is False`.
- `test_time_stop_range` — RANGE config has `time_stop_bars_range=60` → `plan.time_stop_bars == 60`.
- `test_time_stop_trending_none` — TRENDING default → `plan.time_stop_bars is None`.
- `test_no_exception_on_bad_input` — `entry_px=0`, `entry_px<0`, `features={}`, `stop_plan.r_unit=0` → returns `None`, no raise.
- `test_build_context_from_signal_with_target_plan` — calling updated `build_context_from_signal(..., target_plan=plan)` produces `PreTradeContext` where `exit_rules.targets` is non-empty and `exit_rules.invalidation_price == stop_plan.stop_px`.
- `test_build_context_from_signal_no_target_plan` — `target_plan=None` → `exit_rules.targets == []` (backward compatible).
- `test_funding_positive_rate_reduces_long_target` — positive `funding_rate` in features reduces `net_target_1_px` for LONG.
- `test_funding_positive_rate_improves_short_target` — positive `funding_rate` (LONG pays SHORT) improves SHORT net target.

### integration (not required for this story)

No integration tests in this story. The call chain (HLTAAgent / HLRiskAgent → `build_context_from_signal`) is covered by existing `test_hl_risk_agent.py` and `test_hl_ta_agent.py` once the signature change is merged; verify those tests still pass with `make test-hl`.

## Do not touch

- `contracts/` — HL track boundary; never import from here.
- Polymarket agents, executor, or TA agents.
- `src/execution/oms.py`, `src/execution/paper_sim.py` — Story 06 responsibility.
- `src/risk/hl_limits.py` — Story 07 (portfolio heat) responsibility.
- `src/venues/hyperliquid/exchange_client.py` — trigger order placement is Story 06.
- `src/strategy/regime_classifier.py` — Story 231, already shipped; only read its output key.
- `ExitPlaybook` dataclass shape — do not add new fields; populate existing `targets`, `partials`, `invalidation_price` only.

## Pre-conditions / notes

### Depends on Story 02 outputs

- `StopPlan` dataclass from Story 02 must provide: `stop_px: float`, `stop_distance: float` (price units), `r_unit: float` (= `stop_distance`), `side: Side`. This story consumes `stop_plan.stop_px` and `stop_plan.r_unit`.
- If Story 02 is not yet merged when implementing this story, stub `StopPlan` as a minimal `@dataclass(stop_px: float, r_unit: float, side: Side)` in `src/exits/target_planner.py` and update to the real import once Story 02 lands.

### Verified current state

- `ExitPlaybook.targets` is `list[float]` — price levels, not size fractions. `partials` is also `list[float]`. The planner must emit price levels for targets and the `partial_size_pct` as a float stored separately in `TargetPlan` (Story 06 interprets it; `ExitPlaybook.partials` can carry the fraction value as a single-element list `[partial_size_pct]` if needed for serialization).
- `build_context_from_signal` currently ignores any `stop_plan` / `target_plan`. Adding kwargs is additive and backward-compatible.
- `features["funding_rate"]` is the 8-hour HL funding rate (from `Funding.funding_rate` in `src/domain/events.py`, comment: "0.0001 = 0.01% per 8h"). Divide by 8 to get per-hour rate. [VERIFY: HL funding settlement interval — hl_exit_engine_feedback.md §Phase1-Corrections states "Funding paid hourly (8h rate)"].
- `features["atr_1m"]` is the 14-period (default) Wilder ATR on 1m bars from `StreamingATR`. The Chandelier spec calls for ATR(22). A dedicated 22-period ATR is NOT currently in `FEATURE_NAMES`. Two options: (a) use `atr_1m` as approximation and document the deviation, or (b) add `atr_22_1m` to `FEATURE_NAMES` and `OnlineFeatureEngine`. Recommended: use `atr_1m` for v1 (document as known approximation; Story 231's `RegimeClassifier` already uses `atr_1m`), add proper ATR(22) in a follow-up. Mark this as [VERIFY/TODO] in code comment.
- `compute_size` in `hl_sizing.py` uses a k*ATR PROXY, not a real stop level. This story produces the real stop level (from Story 02 `StopPlan`) which will eventually replace that proxy in Story 03. No changes to `compute_size` in this story.

### [VERIFY] items (flag before hardcoding)

1. HL funding interval: confirmed hourly per hl_exit_engine_feedback.md. `funding_rate` in features is the 8h rate → divide by 8 for per-hour rate.
2. Chandelier k=3.0, period=22: confirmed in hl_exit_engine_feedback.md §Phase1-Corrections. Use `atr_1m` (period 14) as approximation; document deviation.
3. HL liquidation margin formula: not needed directly in this story (Story 03 / perps guard Story 06 responsibility), but the net target must be well inside liquidation — assert `net_target_1_px` does not exceed the estimated liquidation price if that value is available in features. If not available, skip this check and flag it for Story 06.
4. Taker fees: HL taker fee confirmed ~2.5–5 bps depending on tier — use conservative 5 bps per leg; make configurable.
