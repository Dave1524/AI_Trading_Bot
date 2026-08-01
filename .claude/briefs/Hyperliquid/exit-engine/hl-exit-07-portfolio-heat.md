# Brief: Portfolio Heat & Correlation Risk Engine

**Spec:** SPEC-009 S10  **Track:** HL  **Date:** 2026-06-08  **Story:** 07  **Depends on:** Story 03 (risk_per_trade_pct defined, R per trade computed)

## Goal

Track open portfolio risk as a sum of active R-values across all open positions and apply a simple sector/correlation map to identify concentrated crypto exposure. Add a pre-trade gate in `HLRiskAgent` that rejects (or logs a hard-reject reason) any new signal that would push portfolio heat or sector heat past configured limits. Closes the portfolio heat & correlation concern from EXIT_ENGINE_REVIEW.md S4 and hl_exit_engine_feedback.md S1.

## Acceptance criteria

- `PortfolioHeatEngine.compute_heat(positions, risk_per_trade_pct, capital_usd)` returns a `HeatSnapshot` containing `portfolio_heat_R: float`, `sector_heat: dict[str, float]`, and `per_position_R: dict[str, float]`, all computed without Redis I/O.
- `PortfolioHeatEngine.check_new_trade(snapshot, new_symbol, new_R, sector_map)` returns `RiskDecision(approved, reason)` where reason is one of `"ok"`, `"portfolio_heat_exceeded"`, `"sector_heat_exceeded"`.
- A signal that would push `portfolio_heat_R + new_R > max_portfolio_heat_R` is vetoed with reason `"portfolio_heat_exceeded"`.
- A signal that would push the sector's heat `(sector_heat[sector] + new_R) > max_sector_heat_R` is vetoed with reason `"sector_heat_exceeded"`.
- A symbol not in `sector_map` falls into the `"crypto"` default sector — it is still counted.
- `HLRiskAgent._process_signal()` calls the heat check after `check_exposure` passes; a heat veto writes feedback with reason `"portfolio_heat"` or `"sector_heat"` and increments `rejects_total`.
- `HLRiskAgent` reads the open positions dict it already has in scope (`positions` from `hl:executor:positions`); no additional Redis read is added.
- On any exception in `PortfolioHeatEngine`, return `RiskDecision(approved=True, reason="gate_error")` (fail-open matches existing `HLRiskLimits` pattern).
- With zero open positions, heat is `0.0` for both portfolio and all sectors.
- With ATR warmup (Story 03 returns `R=0.0`), heat contribution is `0.0` — the gate is not tripped.
- New config keys `max_portfolio_heat_R` and `max_sector_heat_R` are present in `DEFAULT_HL_RISK_CONFIG` with defaults `5.0` and `3.0` respectively. Config schema does not change (these live in the risk dict, not `GlobalConfig.risk`).
- `tests/unit/test_hl_portfolio_heat.py` passes under `make test-hl`.

## Files to modify

- `src/risk/hl_limits.py` — import and delegate to `PortfolioHeatEngine`; expose `check_portfolio_heat(snapshot, new_symbol, new_R, sector_map)` as a thin wrapper returning `RiskDecision`. No existing method signatures change.
- `src/risk/hl_default_risk_config.py` — add keys: `max_portfolio_heat_R: 5.0`, `max_sector_heat_R: 3.0`, `sector_map: {}` (empty dict as default; populated by operator in `config/defaults.yaml`).
- `src/agents/hl_risk_agent.py` — after the `check_exposure` block, call `self._risk_limits.check_portfolio_heat(...)`. On veto: `_write_feedback(symbol, "portfolio_heat"/"sector_heat", confidence)` + `_metrics.increment("rejects_total")` + `return`. Pass `heat_snapshot` built from `positions` (already in scope), `risk_per_trade_pct` (from `risk_config`), and `capital_usd`.
- `src/redis_layer/keys.py` — add helper `hl_portfolio_heat_snapshot(symbol: str) -> str` returning `"hl:portfolio:heat:{symbol}"` for optional debug publishing (see Design notes). Add entry to `KEY_REGISTRY`.

## Files to create

- `src/risk/portfolio_heat.py` — contains `HeatSnapshot` dataclass, `SECTOR_MAP_DEFAULT`, `PortfolioHeatEngine` class.
- `tests/unit/test_hl_portfolio_heat.py` — all unit cases listed in Test plan.

## New interfaces

```python
# src/risk/portfolio_heat.py

from dataclasses import dataclass, field
from risk.hl_limits import RiskDecision   # same module, no circular import

SECTOR_MAP_DEFAULT: dict[str, str] = {}   # populated by config; missing → "crypto"

@dataclass(frozen=True)
class HeatSnapshot:
    portfolio_heat_R: float
    sector_heat: dict[str, float]          # {sector_name: sum_R}
    per_position_R: dict[str, float]       # {symbol: R_value}

class PortfolioHeatEngine:
    def __init__(self, config: dict) -> None:
        # config keys: max_portfolio_heat_R (default 5.0),
        #              max_sector_heat_R    (default 3.0),
        #              sector_map           (default {})
        ...

    def compute_heat(
        self,
        positions: dict,          # shape from hl:executor:positions: {symbol: {side, size, entry_px, stop_px?}}
        risk_per_trade_pct: float,# from risk_config, e.g. 0.01
        capital_usd: float,
    ) -> HeatSnapshot:
        # For each symbol in positions, compute R:
        #   if stop_px present: R = abs(entry_px - stop_px) * size / (risk_per_trade_pct * capital_usd)
        #   else fallback: R = 1.0  (conservative: each unquantified position counts as 1R)
        # portfolio_heat_R = sum of per_position_R values
        # sector_heat computed by grouping symbols via sector_map
        ...

    def check_new_trade(
        self,
        snapshot: HeatSnapshot,
        new_symbol: str,
        new_R: float,
        sector_map: dict[str, str],
    ) -> RiskDecision:
        # approved=False if portfolio_heat_R + new_R > max_portfolio_heat_R
        # approved=False if sector_heat[sector] + new_R > max_sector_heat_R
        # otherwise approved=True, reason="ok"
        ...
```

```python
# Extension to src/risk/hl_limits.py
class HLRiskLimits:
    # Existing __init__ + existing methods unchanged.

    def check_portfolio_heat(
        self,
        snapshot: "HeatSnapshot",
        new_symbol: str,
        new_R: float,
        sector_map: dict[str, str],
    ) -> RiskDecision:
        # Thin wrapper: self._heat_engine.check_new_trade(snapshot, new_symbol, new_R, sector_map)
        # Constructed in __init__ from config
        ...
```

```python
# New Redis key helper (src/redis_layer/keys.py)
def hl_portfolio_heat_snapshot(symbol: str) -> str:
    """Optional debug key: last HeatSnapshot published for a symbol (JSON)."""
    return f"hl:portfolio:heat:{symbol}"
```

Heat snapshot is NOT required to be published to Redis on the hot path (avoid extra write per cycle). Publishing is an optional debug hook that `HLRiskAgent` can call with `try/except` after approve.

## Design notes (rule-based + cited)

### Portfolio heat formula (SPEC-009 S10)

```
portfolio_heat_R = Σ_{i in open_positions} R_i

where R_i = (entry_px_i - stop_px_i) * size_i  /  (risk_per_trade_pct * capital_usd)
         = realized_stop_distance_usd_i / R_dollar_value
```

- **Principle**: Every trade risks exactly 1R when it opens (Phase-1 tenet 2: stop defined before entry, non-negotiable). Portfolio heat counts whole R-units at risk simultaneously.
- **Fallback when stop_px is missing** (pre-Story 02/03 positions with no stop on record): count as 1R. This is conservative and correct: an unprotected position is at least as risky as a fully-stopped one.
- **Source**: EXIT_ENGINE_REVIEW.md S4: "Portfolio Heat = Σ Open R"; hl_exit_engine_feedback.md S1: "Add correlation-aware sizing / marginal VaR"; Phase-1 principle 2 (stop defines R).

### Sector / correlation map (SPEC-009 S10)

```
sector_heat[sector] = Σ_{i where sector_map.get(symbol_i, "crypto") == sector} R_i
```

- v1 sector map is a static config dict `{symbol: sector_label}`. No ML; no live correlation.
- Default sector label `"crypto"` for any unmapped symbol. This means an all-BTC/ETH/SOL book has all heat in one sector — which is the correct conservative assumption given high crypto correlation.
- Example map (populate in `config/defaults.yaml` under `hl.risk.sector_map`):
  ```yaml
  sector_map:
    BTC: "crypto_majors"
    ETH: "crypto_majors"
    SOL: "crypto_alts"
    AVAX: "crypto_alts"
  ```
- **Reviewer reference**: EXIT_ENGINE_REVIEW.md S4: "Crypto assets are highly correlated ... BTC=1R, ETH=1R, SOL=1R, ENA=1R... actual portfolio risk may be much higher."
- v2 extension: replace static map with live correlation matrix / marginal-VaR (note extension point in `PortfolioHeatEngine` docstring; no code scaffold needed now).

### Limits (SPEC-009 S10)

| Limit | Config key | Default | Rationale |
|-------|-----------|---------|-----------|
| Max portfolio heat | `max_portfolio_heat_R` | 5.0 | 5 simultaneous 1R positions; at 1% risk/trade = 5% portfolio exposure [VERIFY empirically] |
| Max sector heat | `max_sector_heat_R` | 3.0 | 3R in any correlated sector caps correlation damage [VERIFY empirically] |

**[VERIFY]**: These defaults are derived from the reviewer's example (EXIT_ENGINE_REVIEW.md S4). Tune after 500-trade paper run via MAE/MFE analysis (Story 01) once sufficient data is available.

### Integration point in HLRiskAgent (SPEC-009 S10)

Insert after `check_exposure` passes (line ~294 in current `hl_risk_agent.py`):

```python
# Portfolio heat gate (SPEC-009 S10)
heat_snapshot = self._risk_limits.build_heat_snapshot(positions, self._capital_usd)
heat_check = self._risk_limits.check_portfolio_heat(
    heat_snapshot,
    new_symbol=symbol,
    new_R=self._risk_config.get("risk_pct", 0.01),   # 1R per trade by definition
    sector_map=self._risk_config.get("sector_map", {}),
)
if not heat_check.approved:
    self._write_feedback(symbol, heat_check.reason, signal.confidence)
    self._metrics.increment("rejects_total")
    return
```

`new_R=1.0` by fixed-fractional design: every approved trade risks exactly 1R = `risk_per_trade_pct * capital_usd`. Passing the fraction (not the dollar value) keeps the heat tally dimensionless and comparable across capital sizes.

`build_heat_snapshot` is an additional thin method on `HLRiskLimits` that calls `PortfolioHeatEngine.compute_heat(positions, risk_per_trade_pct, capital_usd)`.

### Failure-safe (SPEC-009 S9)

`PortfolioHeatEngine.compute_heat` and `check_new_trade` must catch all exceptions and return fail-open (`RiskDecision(approved=True, reason="gate_error")`). This matches `HLRiskLimits.check_exposure`. Log the exception at WARNING level. The upstream notional exposure check (`check_exposure`) already limits notional risk; the heat gate is additive, not a replacement.

### R-denominator clarification (SPEC-009 S4)

`risk_per_trade_pct * capital_usd` = dollar value of 1R. Story 03 will write `stop_px` into position records; until then the fallback R=1.0 is correct. Do NOT block trading purely because stop_px is absent — that would regress the system to Snag #36 state.

### No Redis I/O on hot path

`PortfolioHeatEngine` receives `positions` as a plain Python dict (already fetched by `HLRiskAgent._process_signal`). No additional Redis reads. Optional debug publish of `HeatSnapshot` goes through a try/except with no effect on the gate result.

## Test plan

**`tests/unit/test_hl_portfolio_heat.py`:**

- `test_empty_positions_zero_heat` — `compute_heat({}, 0.01, 10000)` → all zeros.
- `test_single_position_with_stop_px` — position with `stop_px` set → `per_position_R` computed from formula; `portfolio_heat_R == per_position_R[symbol]`.
- `test_single_position_no_stop_px_fallback` — position without `stop_px` key → `per_position_R[symbol] == 1.0`.
- `test_portfolio_heat_sum` — two positions each contributing 1.5R → `portfolio_heat_R == 3.0`.
- `test_sector_heat_grouping` — BTC + ETH in "crypto_majors", SOL in "crypto_alts"; verify sector sums.
- `test_unmapped_symbol_defaults_to_crypto` — symbol not in sector_map counted in "crypto" sector.
- `test_check_new_trade_approved` — heat at 2R, new_R=1.0, limit=5.0 → approved.
- `test_check_new_trade_rejected_portfolio` — heat at 4.5R, new_R=1.0, limit=5.0 → `"portfolio_heat_exceeded"`.
- `test_check_new_trade_rejected_sector` — sector heat at 2.5R, new_R=1.0, sector limit=3.0 → `"sector_heat_exceeded"`.
- `test_check_new_trade_both_exceeded_portfolio_wins` — both limits exceeded; reason is `"portfolio_heat_exceeded"` (portfolio checked first).
- `test_compute_heat_exception_does_not_raise` — corrupt positions dict → returns safe HeatSnapshot with zeros.
- `test_check_new_trade_exception_does_not_raise` — deliberate exception (monkeypatch) → `approved=True, reason="gate_error"`.
- `test_zero_R_atr_warmup_no_trip` — new_R=0.0 (ATR warmup) → approved even with heat at limit-0.001.

**`tests/unit/test_hl_limits.py` (extend existing `TestHLRiskLimits`):**

- `test_check_portfolio_heat_delegates` — `HLRiskLimits.check_portfolio_heat(...)` returns the same result as direct `PortfolioHeatEngine.check_new_trade(...)`.
- `test_default_config_heat_limits` — `HLRiskLimits({})` constructs without error; default limits are 5.0 / 3.0.

**`tests/unit/test_hl_risk_agent.py` (extend):**

- `test_portfolio_heat_veto_blocks_signal` — mock `check_portfolio_heat` to return `approved=False, reason="portfolio_heat_exceeded"`; assert the signal is not added to `hl_risk_approved`.
- `test_sector_heat_veto_writes_feedback` — mock veto; assert `hl_risk_feedback` hash contains `reason="sector_heat"`.

## Do not touch

- `contracts/` (HL track boundary — no imports from this module)
- Polymarket agents, risk, or executor code
- `src/pre_trade/` (not modified in this story)
- `src/execution/oms.py` or `src/execution/paper_sim.py`
- `src/strategy/regime_classifier.py` (regime consumed in Stories 02/04, not here)
- `src/risk/hl_circuit_breakers.py`, `src/risk/hl_kill_switch.py`

## Pre-conditions / notes

- **Depends on Story 03**: `stop_px` field in position records. Until Story 03 lands, the fallback (R=1.0 per position) applies. The heat engine must be functional without `stop_px` — do not guard on its presence.
- **Verified position shape** (from `hl_executor_agent.py` `_publish_state`, line ~369-380): `{symbol: {"side": str, "size": float, "entry_px": float}}`. Story 03 will add `stop_px`. The heat engine must handle both shapes.
- **Verified `HLRiskLimits.__init__(config: dict)`** — pass a dict, not kwargs. Confirmed at `hl_limits.py:24`.
- **Verified `RiskDecision`** — `dataclass(frozen=True)` with `approved: bool`, `reason: str`. Import from `risk.hl_limits`, NOT `adapters.types` (two distinct types — CLAUDE.md contract pitfall).
- **[VERIFY]** Default limits `max_portfolio_heat_R=5.0` and `max_sector_heat_R=3.0` are illustrative (EXIT_ENGINE_REVIEW.md S4). Confirm against paper-run data before tightening; do not hard-code in logic.
- **[VERIFY]** HL funding interval: confirmed hourly (8h rate paid every hour) per hl_exit_engine_feedback.md. Not directly relevant to this story but note for Story 04/06 net expectancy calculations.
- `make test-hl` must pass; `make lint` must pass. Run both before marking done.
