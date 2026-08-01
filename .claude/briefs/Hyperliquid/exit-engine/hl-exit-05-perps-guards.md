# Brief: Perps Liquidation- and Funding-Aware Guard

**Spec:** SPEC-009 S6  **Track:** HL  **Date:** 2026-06-08  **Story:** 05  **Depends on:** Story 02 (stop distance), Story 03 (size/leverage)

## Goal

Implement a pre-trade guard module (`src/risk/hl_perps_guard.py`) that verifies the computed stop-price sits comfortably inside the liquidation price (rule: `liq_distance >= liq_buffer_mult * stop_distance`, default 2.5x) and rejects or size-reduces the trade if the constraint cannot be satisfied. Extends `HLRiskLimits` with a `check_perps_guards` method that bundles the liquidation check and a funding-awareness adjuster, both returning `RiskDecision(approved, reason)`. Closes reviewer concerns: EXIT_ENGINE_REVIEW.md §5 (stop-failure / exchange-failure handling), hl_exit_engine_feedback.md §3 (execution reality), §4 (funding costs and net expectancy), and epic P1/P2/P3.

## Acceptance criteria

- `compute_liquidation_price(entry_px, side, leverage, maintenance_margin_rate) -> float` returns a deterministic float for LONG and SHORT; raises `ValueError` for invalid inputs (leverage <= 0, maintenance_margin_rate < 0 or >= 1).
- `check_liquidation_buffer(entry_px, stop_px, liq_px, side) -> RiskDecision` returns `approved=False, reason="liquidation_too_close"` when `|entry_px - liq_px| < liq_buffer_mult * |entry_px - stop_px|`; returns `approved=True, reason="ok"` when buffer satisfied.
- When `liq_px` cannot be computed (input error), `check_liquidation_buffer` returns `approved=False, reason="liquidation_unknown"` — failure-safe (never defaults to approved=True).
- `check_funding_bias(funding_rate, hold_hours, stop_distance_pct, target_distance_pct) -> FundingDecision` returns `max_hold_hours` (capped from config) and `net_target_distance_pct` (gross target minus expected funding drain); flags `funding_headwind=True` when funding_drain >= funding_headwind_threshold (default 0.30 * stop_distance_pct).
- `HLRiskLimits.check_perps_guards(entry_px, stop_px, size_usd, capital_usd, side, leverage, features) -> RiskDecision` calls both sub-checks; returns the first failure found; passes on all gates with `reason="ok"`.
- ATR warmup / `None` feature values: guard returns `approved=False, reason="features_unavailable"`.
- `funding_rate` absent from features dict: `check_funding_bias` uses `funding_rate=0.0` and logs a warning (funding is optional; guard still approves on liquidation gate alone).
- All methods never raise — catch-all returns `approved=False, reason="gate_error"` (stronger than existing HLRiskLimits defaults which return `approved=True` on error).
- Unit tests achieve >= 10 distinct cases covering: happy path LONG, happy path SHORT, buffer violation, zero ATR/warmup, None liq_px, funding headwind flag, funding absent, size-reduction suggestion, gate_error path.
- `make test-hl` passes with zero regressions on existing `tests/unit/test_hl_limits*.py` and new file.

## Files to modify

- `src/risk/hl_limits.py` — add `check_perps_guards(entry_px, stop_px, size_usd, capital_usd, side, features) -> RiskDecision` method that delegates to the new guard module; add config keys `liq_buffer_mult` (default 2.5) and `maintenance_margin_rate` (default 0.005 — [VERIFY]) to `__init__` parsing.
- `config/defaults.yaml` — add under HL risk block: `liq_buffer_mult: 2.5`, `maintenance_margin_rate: 0.005`, `funding_headwind_threshold_r: 0.30`, `max_hold_hours: 48`.

## Files to create

- `src/risk/hl_perps_guard.py` — pure-function module: `compute_liquidation_price`, `check_liquidation_buffer`, `check_funding_bias`, `FundingDecision` dataclass. No Redis, no agents, no side effects.
- `tests/unit/test_hl_perps_guard.py` — unit tests for the guard module and the new `HLRiskLimits.check_perps_guards` method.

## New interfaces

```python
# src/risk/hl_perps_guard.py

from dataclasses import dataclass
from domain.types import Side  # Side.LONG / Side.SHORT only


@dataclass(frozen=True)
class FundingDecision:
    funding_headwind: bool           # True when funding drain >= threshold * stop_distance
    funding_drain_pct: float         # expected total drain as pct of entry price
    net_target_distance_pct: float   # gross_target_pct - funding_drain_pct (may be negative)
    max_hold_hours: float            # config cap; caller may tighten based on funding_headwind


def compute_liquidation_price(
    entry_px: float,
    side: Side,
    leverage: float,
    maintenance_margin_rate: float,  # [VERIFY] HL formula — see Design Notes
) -> float:
    """Return the mark price at which the position is liquidated.

    Raises ValueError on invalid inputs (leverage <= 0, mmr < 0 or >= 1).
    """
    ...


def check_liquidation_buffer(
    entry_px: float,
    stop_px: float,
    liq_px: float | None,
    side: Side,
    liq_buffer_mult: float = 2.5,
) -> "RiskDecision":  # risk.hl_limits.RiskDecision
    """Verify liq_distance >= liq_buffer_mult * stop_distance.

    Returns approved=False, reason="liquidation_unknown" if liq_px is None.
    Returns approved=False, reason="liquidation_too_close" if buffer violated.
    Returns approved=True,  reason="ok" otherwise.
    Never raises.
    """
    ...


def check_funding_bias(
    funding_rate: float,         # per-interval rate (e.g. 0.0001 per 1h — [VERIFY])
    funding_interval_hours: float,  # HL = 1.0 — [VERIFY]
    hold_hours: float,
    stop_distance_pct: float,    # |entry - stop| / entry
    target_distance_pct: float,  # |target - entry| / entry
    funding_headwind_threshold: float = 0.30,  # fraction of stop_distance_pct
    max_hold_hours: float = 48.0,
) -> FundingDecision:
    """Compute expected funding drain and flag headwind.

    funding_drain_pct = abs(funding_rate) * (hold_hours / funding_interval_hours)
    funding_headwind  = funding_drain_pct >= funding_headwind_threshold * stop_distance_pct
    net_target        = target_distance_pct - funding_drain_pct  (direction-adjusted)
    Never raises.
    """
    ...
```

```python
# Extension to src/risk/hl_limits.py

class HLRiskLimits:
    def check_perps_guards(
        self,
        entry_px: float,
        stop_px: float,
        size_usd: float,
        capital_usd: float,
        side: Side,
        features: dict,  # hl:features:{symbol}:latest snapshot
    ) -> RiskDecision:
        """Bundle liquidation-buffer and funding-awareness checks.

        Returns first failure found; approved=True reason="ok" only if all pass.
        Returns approved=False reason="features_unavailable" if features is empty/None.
        Never raises; catch-all returns approved=False reason="gate_error".
        """
        ...
```

No new Redis keys. Guard is purely stateless computation; its output is consumed by `HLRiskAgent` before the signal enters `hl:risk_approved:{symbol}`.

## Design notes (rule-based + cited)

### Liquidation price formula (S6, P1)

**[VERIFY] HL uses mark-price liquidation with isolated-margin. Provisional formula:**

```
LONG:  liq_px = entry_px * (1 - 1/leverage + maintenance_margin_rate)
               = entry_px * (1 - initial_margin_rate + maintenance_margin_rate)
SHORT: liq_px = entry_px * (1 + 1/leverage - maintenance_margin_rate)

where:
  initial_margin_rate   = 1 / leverage
  maintenance_margin_rate ≈ 0.5%  [VERIFY against HL venue docs for each asset tier]
```

Example (BTC, 10x leverage, mmr=0.5%):
- LONG entry 50,000 → liq = 50,000 * (1 - 0.10 + 0.005) = 50,000 * 0.905 = 45,250
- stop at 2 * ATR = 2 * 500 = 1,000 below → stop_px = 49,000
- stop_distance = 1,000; liq_distance = 50,000 - 45,250 = 4,750
- ratio = 4,750 / 1,000 = 4.75 >= 2.5 → approved

**[VERIFY]:** HL liquidation docs, whether cross-margin changes the formula, per-asset maintenance margin tiers, and whether the formula applies at max-account leverage vs per-position leverage.

Principle citation: Epic P1 — "Stop must sit well inside liquidation: liq distance >= ~2-3x stop distance."

### Leverage derivation from size (S6, S4)

Leverage implied by a sized position is:

```
notional_usd = size_contracts * entry_px
leverage     = notional_usd / (capital_usd * initial_margin_rate)
```

Story 03 will expose `leverage` as part of its sizing output so this guard can receive it directly. Until Story 03 ships, derive from `size_usd` and `capital_usd`:

```
implied_leverage = size_usd / (capital_usd * (1 / configured_leverage))
```

Use Story 03's leverage output when available (dependency injection via `features` or direct param).

### Buffer multiplier (S6)

Default `liq_buffer_mult = 2.5` (midpoint of epic P1 "~2-3x"). Conservative direction is safer: higher multiplier means tighter effective leverage is accepted. The multiplier is configurable; the pre-live gate in Story 08 can tune it from MAE/MFE data.

### Funding-aware target adjustment (S6, P2, P3)

Funding on HL is **hourly** (8h nominal rate / 8 → hourly). [VERIFY: current HL funding mechanism — some sources indicate 1h payment interval with a time-weighted rate].

```
funding_drain_pct = |funding_rate_per_interval| * (hold_hours / funding_interval_hours)
net_target        = gross_target_pct - sign(position) * cumulative_funding_pct
```

When `funding_drain_pct >= 0.30 * stop_distance_pct`, flag `funding_headwind=True`. Callers (Story 04 target layer) use this to:
1. Widen gross target so net target still clears breakeven.
2. Cap `max_hold_hours` to `max_hold_hours_config` (default 48h).

This does not block the trade — it is an advisory output piped to Story 04. Story 05 only blocks on the liquidation guard.

Principle citation: Epic P2 — "Net target must clear funding+fees+slippage." hl_exit_engine_feedback.md §4 — "Model expected net R including funding (hourly on HL), fees, and slippage."

### Failure-safe rule (S9, P3)

Any computation error in the liquidation path returns `approved=False, reason="gate_error"` — stronger than existing HLRiskLimits `approved=True` default. Rationale: a position entered without a known liquidation buffer is unacceptably risky on leverage. EXIT_ENGINE_REVIEW.md §5: "If an open position exists and a valid protective stop cannot be verified, immediately flatten."

### Regime interaction (S3.1)

The guard does not read regime directly. Story 02 sets `k_atr` based on regime, which changes `stop_px`. A tighter stop (trending regime, wider k) → larger stop_distance → naturally raises the required liquidation buffer. The liquidation guard is therefore regime-aware by proxy. No regime read inside this module.

### [VERIFY] checklist

| Item | Default used | Must verify |
|---|---|---|
| HL maintenance margin rate | 0.5% (0.005) | HL docs, per-asset tier |
| HL liquidation formula (isolated vs cross) | isolated-margin provisional | HL venue docs |
| HL funding interval | 1h | HL API / funding rate field in OI event |
| HL funding rate field name in features | `funding_rate` (FEATURE_NAMES confirmed) | `src/features/registry.py` already has `funding_rate` |
| Turtle N stop (2N) | k_atr=2.0 already in hl_sizing.py | Confirmed in existing code |
| liq_buffer_mult sweet spot | 2.5 | Tune from MAE data (Story 08 gate) |

## Test plan

### Unit: `tests/unit/test_hl_perps_guard.py`

| Case | What is asserted |
|---|---|
| `compute_liquidation_price` LONG 10x mmr=0.005 | liq < entry, correct float |
| `compute_liquidation_price` SHORT 10x mmr=0.005 | liq > entry, correct float |
| `compute_liquidation_price` invalid leverage=0 | raises `ValueError` |
| `check_liquidation_buffer` buffer satisfied (ratio 4.75 >= 2.5) | `approved=True, reason="ok"` |
| `check_liquidation_buffer` buffer violated (ratio 1.5 < 2.5) | `approved=False, reason="liquidation_too_close"` |
| `check_liquidation_buffer` liq_px=None | `approved=False, reason="liquidation_unknown"` |
| `check_funding_bias` low funding, no headwind | `funding_headwind=False`, correct drain |
| `check_funding_bias` high funding headwind triggered | `funding_headwind=True`, max_hold_hours=48 |
| `check_funding_bias` funding_rate=0 | `funding_drain_pct=0.0, funding_headwind=False` |
| `HLRiskLimits.check_perps_guards` features=None | `approved=False, reason="features_unavailable"` |
| `HLRiskLimits.check_perps_guards` all gates pass | `approved=True, reason="ok"` |
| `HLRiskLimits.check_perps_guards` liquidation gate fails | `approved=False, reason="liquidation_too_close"` |
| `HLRiskLimits.check_perps_guards` exception in compute | `approved=False, reason="gate_error"` |

Use `fakeredis` fixture only if needed for integration; all guard functions are pure — no Redis required in unit tests.

### Integration (applicable)

Not required for Story 05. Integration coverage comes from Story 06 (OMS gate) and Story 08 (backtest replay). Story 05 guard functions are pure; integration test that `HLRiskAgent` calls `check_perps_guards` lives in Story 06's test file.

## Do not touch

- `contracts/` (HL track boundary — hard rule)
- `src/agents/` Polymarket agents
- `src/executor/` Polymarket executor
- `src/venues/hyperliquid/exchange_client.py` — trigger-order additions are Story 06's scope
- `src/pre_trade/context.py` — stop_loss population is Story 02/03 scope
- `src/strategy/regime_classifier.py` — guard reads regime only indirectly via stop_px

## Pre-conditions / notes

- Story 02 must have computed `stop_px` and placed it in `PreTradeContext.stop_loss` before this guard is called. Until Story 02 ships, tests use literal `entry_px` and `stop_px` values.
- Story 03 must have sized the position and derived `leverage`; until Story 03 ships, tests use explicit `leverage` parameter.
- `funding_rate` is already in `FEATURE_NAMES` (`src/features/registry.py` line 23) and carried in `hl:features:{symbol}:latest`. No new feature ingestion needed.
- `HLRiskLimits(config: dict)` constructor signature confirmed — pass a dict, not kwargs.
- `risk.hl_limits.RiskDecision != adapters.types.RiskDecision` — this module uses only `risk.hl_limits.RiskDecision`.
- `Side.LONG` / `Side.SHORT` only — confirmed in `domain/types.py`. Never `Side.BUY` / `Side.SELL`.
- All `exchange_ts` are `int` milliseconds — not used in this module (pure math, no events).
- The `liq_buffer_mult=2.5` default is conservative; empirical tuning from Story 08 MAE/MFE data is the intended update path (S14 [VERIFY] items).
- Failure-safe: any path that cannot confirm the liquidation buffer MUST return `approved=False`. Existing HLRiskLimits methods return `approved=True` on error — this guard deliberately diverges from that convention for the liquidation check.
